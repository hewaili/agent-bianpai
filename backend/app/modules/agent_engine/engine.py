from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from app.core.database import SessionLocal
from app.core.deps import UserContext
from app.core.response import AppError
from app.db.models import InAppNotification, KnowledgeBase, KnowledgeGap, Tool
from app.modules.ai_gateway.service import ai_gateway
from app.modules.dms_kb.retrieval import retrieve_chunks
from app.modules.tools_sandbox.executor import tool_executor
from app.modules.tools_sandbox.sandbox_client import run_python

VAR_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
EXPR_RE = re.compile(r"^([\w.]+)\s*(==|!=|>=|<=|>|<)\s*(.+)$")


class GraphState(TypedDict, total=False):
    query: str
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    variables: dict[str, Any]
    citations: list[dict]
    reply: str
    route: str
    route_reason: str | None
    forced_local: bool
    pii_masked: bool
    steps: int


def emit(payload: dict[str, Any]) -> None:
    try:
        from langgraph.config import get_stream_writer

        get_stream_writer()(payload)
    except Exception:
        return


def resolve_path(state: GraphState, path: str) -> Any:
    parts = path.split(".")
    if parts[0] == "sys":
        return state.get("inputs", {}).get("__sys__", {}).get(".".join(parts[1:]))
    if parts[0] == "vars":
        return state.get("variables", {}).get(".".join(parts[1:]))
    if parts[0] == "outputs":
        cur: Any = state.get("outputs", {})
        parts = parts[1:]
    else:
        cur = state.get("outputs", {})
    for p in parts:
        if isinstance(cur, dict):
            cur = cur.get(p)
        else:
            return None
    return cur


def to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list)):
        try:
            return json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            return str(value)
    return str(value)


def render_template(template: str, state: GraphState, local_vars: dict | None = None) -> str:
    """渲染 {{node.field}} 与节点局部变量 {{input}} 插槽。"""

    if not isinstance(template, str):
        return ""

    def _repl(match: re.Match) -> str:
        key = match.group(1)
        if local_vars and key in local_vars:
            value = local_vars[key]
        else:
            value = resolve_path(state, key)
        return "" if value is None else to_text(value)

    return VAR_RE.sub(_repl, template)


def resolve_value(value: Any, state: GraphState) -> Any:
    if isinstance(value, str):
        full = VAR_RE.fullmatch(value.strip())
        if full:
            return resolve_path(state, full.group(1))
        return render_template(value, state)
    if isinstance(value, dict):
        return {k: resolve_value(v, state) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_value(v, state) for v in value]
    return value


def _lookup_ref(node_id: Any, field: Any, state: GraphState) -> Any:
    """按 ref_node_id / ref_field 从上游输出取值，支持 outputList.output 嵌套路径。"""
    if not node_id or not field:
        return None
    if str(node_id) == "sys":
        return state.get("inputs", {}).get("__sys__", {}).get(str(field))
    cur: Any = state.get("outputs", {}).get(str(node_id))
    for part in str(field).split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def resolve_binding(binding: Any, state: GraphState, local_vars: dict | None = None) -> Any:
    """解析变量绑定：ref / literal / 历史模板字符串。"""
    if isinstance(binding, dict):
        kind = binding.get("value_type")
        if kind == "ref":
            return _lookup_ref(binding.get("ref_node_id"), binding.get("ref_field"), state)
        if kind == "literal":
            return render_template(str(binding.get("value", "")), state, local_vars)
        return resolve_value(binding, state)
    if binding is None:
        return None
    if isinstance(binding, str):
        return render_template(binding, state, local_vars)
    return resolve_value(binding, state)


def resolve_inputs(cfg: dict, state: GraphState) -> dict[str, Any]:
    """统一解析节点 config.inputs 为局部变量字典。"""
    bindings = cfg.get("inputs")
    local: dict[str, Any] = {}
    if isinstance(bindings, list):
        for item in bindings:
            if isinstance(item, dict) and item.get("name"):
                local[str(item["name"])] = resolve_binding(item.get("value"), state)
    elif isinstance(bindings, dict):
        for name, spec in bindings.items():
            local[str(name)] = resolve_binding(spec, state)
    return local


def _compact_value(value: Any) -> Any:
    if isinstance(value, list):
        head = [_compact_value(v) for v in value[:3]]
        if len(value) > 3:
            head.append(f"…共 {len(value)} 项")
        return head
    if isinstance(value, dict):
        return {k: _compact_value(v) for k, v in list(value.items())[:8]}
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + "…"
    return value


def eval_expression(expr: str, state: GraphState) -> bool:
    expr = (expr or "").strip()
    if not expr or expr == "default":
        return False
    m = EXPR_RE.match(expr)
    if not m:
        return False
    left = resolve_path(state, m.group(1))
    op, raw = m.group(2), m.group(3).strip()
    if raw.startswith(("'", '"')) and raw.endswith(("'", '"')):
        right: Any = raw[1:-1]
    elif raw.lower() in ("true", "false"):
        right = raw.lower() == "true"
    elif raw.lower() == "null":
        right = None
    else:
        try:
            right = float(raw)
        except ValueError:
            right = raw
    try:
        lv = float(left) if isinstance(left, (int, float)) or (isinstance(left, str) and left.replace(".", "", 1).lstrip("-").isdigit()) else left
    except (TypeError, ValueError):
        lv = left
    if op == "==":
        return str(lv) == str(right)
    if op == "!=":
        return str(lv) != str(right)
    try:
        if op == ">":
            return float(lv) > float(right)  # type: ignore[arg-type]
        if op == "<":
            return float(lv) < float(right)  # type: ignore[arg-type]
        if op == ">=":
            return float(lv) >= float(right)  # type: ignore[arg-type]
        if op == "<=":
            return float(lv) <= float(right)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return False


def node_label(node_type: str) -> str:
    return {
        "start": "开始",
        "kb_retrieve": "知识检索",
        "tool_call": "工具调用",
        "code_python": "Python 代码",
        "llm": "大模型",
        "condition": "条件分支",
        "assign": "变量赋值",
        "input": "输入",
        "output": "输出",
        "reply": "回复",
        "end": "结束",
    }.get(node_type, node_type)


# ---------------------------------------------------------------------------
# 运行时：节点内所有数据库访问都使用独立会话，避免并发冲突
# ---------------------------------------------------------------------------
class AgentRuntime:
    def __init__(
        self,
        user: UserContext,
        kb_max_classification: str = "public",
        *,
        allow_gap_write: bool = True,
        default_model_id: str = "auto_route",
        default_kb_ids: list[str] | None = None,
    ):
        self.user = user
        self.kb_max_classification = kb_max_classification
        # 画布试运行不写入知识缺口，避免调试污染运营数据
        self.allow_gap_write = allow_gap_write
        # 智能体级默认模型；工作流节点 config.model_id 可覆盖
        self.default_model_id = default_model_id or "auto_route"
        # 知识检索节点未显式挂载知识库时，回退到智能体级选择
        self.default_kb_ids = default_kb_ids or []

    async def retrieve(
        self,
        query: str,
        kb_ids: list[str] | None,
        top_k: int,
        threshold: float | None,
    ) -> dict:
        ids = []
        for k in kb_ids or []:
            try:
                ids.append(uuid.UUID(str(k)))
            except ValueError:
                continue
        async with SessionLocal() as db:
            return await retrieve_chunks(
                db, self.user, query=query, kb_ids=ids or None, top_k=top_k, threshold=threshold
            )

    async def record_gap(self, kb_id: str | None, reason: str, query: str) -> None:
        async with SessionLocal() as db:
            kid = None
            owner_id = None
            if kb_id:
                try:
                    kid = uuid.UUID(str(kb_id))
                    kb = await db.get(KnowledgeBase, kid)
                    owner_id = kb.owner_id if kb else None
                except ValueError:
                    kid = None
            gap = KnowledgeGap(
                kb_id=kid, query_text=query, reason=reason, asked_by=self.user.id, assignee_id=owner_id
            )
            db.add(gap)
            await db.flush()
            if owner_id:
                db.add(
                    InAppNotification(
                        recipient_id=owner_id,
                        category="gap_assigned",
                        ref_id=gap.id,
                        title=f"知识缺口待补充：{query[:40]}",
                        payload={"gap_id": str(gap.id), "reason": reason, "query": query},
                    )
                )
            await db.commit()

    async def run_code(self, code: str, inputs: dict, timeout_sec: int) -> dict:
        return await run_python(code, inputs, timeout_sec)

    async def call_tool(self, tool_id: str, params: dict) -> dict:
        async with SessionLocal() as db:
            try:
                tool = await db.get(Tool, uuid.UUID(str(tool_id)))
            except ValueError:
                tool = None
            if not tool:
                raise AppError(f"工具不存在：{tool_id}", code=404, status_code=404)
            return await tool_executor.execute(db, tool, self.user, params)

    async def llm_events(
        self,
        *,
        query: str,
        messages: list[dict],
        mock_answer: str,
        target_id: str | None,
        model_id: str | None = None,
    ) -> AsyncIterator[dict]:
        async with SessionLocal() as db:
            async for evt in ai_gateway.stream(
                db,
                self.user,
                query=query,
                messages=messages,
                mock_answer=mock_answer,
                kb_max_classification=self.kb_max_classification,
                requested_model=model_id or self.default_model_id,
                target_id=target_id,
            ):
                yield evt


def _merge(state: GraphState, node_id: str, payload: dict) -> dict:
    outputs = dict(state.get("outputs", {}))
    outputs[node_id] = payload
    return {"outputs": outputs}


def _build_mock_answer(chunks: list[dict], query: str) -> str:
    if not chunks:
        return "未检索到可引用的有效资料。根据严格拒答策略，本次不作推测性回答。"
    lines = [f"针对“{query}”，依据有权查阅的有效资料整理如下："]
    for i, c in enumerate(chunks[:3], 1):
        content = re.sub(r"\s+", " ", c.get("content", ""))
        content = re.sub(r"#+\s*", "", content)[:220]
        loc = c.get("location") or {}
        lines.append(
            f"{i}. {content}\n   —— 来源：《{c.get('doc_title')}》{c.get('version', '')}"
            f"（{loc.get('section', '正文')}，第 {loc.get('page', 1)} 页）"
        )
    lines.append("以上结论均来自检索片段，可在引用面板核对原文（水印预览）。")
    return "\n\n".join(lines)


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _compact_outputs(payload: dict) -> dict:
    """压缩节点输出供前端内联运行卡片展示，避免整段切片污染 SSE。"""
    out: dict[str, Any] = {}
    for key, value in (payload or {}).items():
        if key in ("outputList",):
            out[key] = [_compact_value(item) for item in (value or [])[:5]]
        elif key == "chunks":
            out[key] = [
                {
                    "doc_title": c.get("doc_title"),
                    "version": c.get("version"),
                    "score": round(float(c.get("score") or 0), 4),
                    "content": (c.get("content") or "")[:160],
                }
                for c in (value or [])[:5]
            ]
        elif key in ("deprecated_chunks", "citations"):
            out[key] = f"{len(value or [])} 条"
        elif isinstance(value, str) and len(value) > 2000:
            out[key] = value[:2000] + "…"
        else:
            try:
                if len(json.dumps(value, ensure_ascii=False, default=str)) > 4000:
                    out[key] = str(value)[:800] + "…"
                    continue
            except (TypeError, ValueError):
                pass
            out[key] = value
    return out


def _kb_query(cfg: dict, state: GraphState) -> str:
    binding = cfg.get("query")
    if isinstance(binding, dict) and binding.get("value_type"):
        return to_text(resolve_binding(binding, state))
    return render_template(cfg.get("query_template", "{{start.query}}"), state)


def _node_inputs(ntype: str, cfg: dict, state: GraphState) -> dict:
    """采集节点解析后的真实入参，用于试运行内联卡片展示。"""
    try:
        if ntype == "start":
            return {"query": state.get("query", ""), "variables": cfg.get("inputs", [])}
        local = resolve_inputs(cfg, state)
        compact = {k: _compact_value(v) for k, v in local.items()}
        if ntype == "kb_retrieve":
            return {
                "Query": _kb_query(cfg, state),
                "kb_ids": cfg.get("kb_ids") or [],
                "top_k": int(cfg.get("top_k", 5)),
                "score_threshold": cfg.get("score_threshold"),
            }
        if ntype == "llm":
            return {
                "vars": compact,
                "system_prompt": render_template(cfg.get("system_prompt", ""), state, local),
                "user_prompt": render_template(
                    cfg.get("user_prompt", "{{start.query}}"), state, local
                ),
                "model_id": cfg.get("model_id") or cfg.get("model_tier") or "auto_route",
                "temperature": cfg.get("temperature", 0.2),
            }
        if ntype == "condition":
            return {"branches": cfg.get("branches", [])}
        if ntype == "input":
            return {"vars": compact}
        if ntype == "output":
            return {
                "message": render_template(cfg.get("message_template", ""), state, local),
                "role": cfg.get("role", "status"),
                "is_final": bool(cfg.get("is_final")),
            }
        if ntype == "code_python":
            return {
                "vars": compact,
                "inputs": compact,
                "code": (cfg.get("code") or "")[:600],
                "timeout_sec": cfg.get("timeout_sec", 5),
            }
        if ntype == "tool_call":
            return {
                "tool_id": cfg.get("tool_id"),
                "params": resolve_value(cfg.get("params", {}), state),
            }
        if ntype in ("reply", "end"):
            return {
                "vars": compact,
                "template": cfg.get("content_template") or cfg.get("output_template", ""),
            }
        if ntype == "assign":
            return {"assignments": resolve_value(cfg.get("assignments", {}), state)}
    except Exception:  # noqa: BLE001
        return {}
    return {}


# ---------------------------------------------------------------------------
# Workflow（确定性画布）编译器
# ---------------------------------------------------------------------------
def build_workflow_graph(dsl: dict, runtime: AgentRuntime):
    nodes = dsl.get("nodes", [])
    edges = dsl.get("edges", [])
    if not nodes:
        raise AppError("DSL 中未定义任何节点", code=400, status_code=400)

    node_map = {n["id"]: n for n in nodes}
    graph = StateGraph(GraphState)
    cond_edges: dict[str, dict[str, str]] = {}
    cond_branches: dict[str, list[str]] = {}

    for edge in edges:
        src = edge.get("source")
        if src and node_map.get(src, {}).get("type") == "condition":
            handle = edge.get("sourceHandle") or "default"
            cond_edges.setdefault(src, {})[handle] = edge.get("target") or END

    for node in nodes:
        if node["type"] == "condition":
            cond_branches[node["id"]] = [
                b.get("branch_id", "default") for b in node.get("config", {}).get("branches", [])
            ]

    def make_node(node: dict):
        nid, ntype, cfg = node["id"], node["type"], node.get("config", {})

        async def _exec(state: GraphState) -> dict:
            extra: dict[str, Any] = {}

            if ntype == "start":
                payload = {"query": state.get("query", "")}
                for inp in cfg.get("inputs", []):
                    name = inp.get("name")
                    if name:
                        payload[name] = state.get("inputs", {}).get(name, state.get("query", ""))
                result = _merge(state, nid, payload)

            elif ntype == "kb_retrieve":
                query = _kb_query(cfg, state)
                res = await runtime.retrieve(
                    query,
                    cfg.get("kb_ids") or runtime.default_kb_ids or [],
                    int(cfg.get("top_k", 5)),
                    cfg.get("score_threshold"),
                )
                output_list = [
                    {
                        "output": c.get("content", ""),
                        "documentId": c.get("doc_id"),
                        "docTitle": c.get("doc_title"),
                        "version": c.get("version"),
                        "score": c.get("score", c.get("vector_score", 0)),
                        "location": c.get("location"),
                    }
                    for c in res["chunks"]
                ]
                payload = {
                    "hit_status": res["hit_status"],
                    "reason": res["reason"],
                    "outputList": output_list,
                    "chunks": res["chunks"],
                    "deprecated_chunks": res["deprecated_chunks"],
                    "citations": res["citations"],
                    "top_score": res["top_score"],
                    "kb_id": (cfg.get("kb_ids") or [None])[0],
                }
                if res["citations"]:
                    emit({"type": "citation", "node": nid, "citations": res["citations"]})
                emit(
                    {
                        "type": "trace",
                        "node": nid,
                        "node_type": ntype,
                        "detail": {
                            "hit_status": res["hit_status"],
                            "reason": res["reason"],
                            "hit_count": len(res["chunks"]),
                            "top_score": res["top_score"],
                            "visible_candidates": res["visible_count"],
                        },
                    }
                )
                result = _merge(state, nid, payload)

            elif ntype == "condition":
                branches = cfg.get("branches", [])
                chosen = "default"
                matched = False
                branch_results: list[dict] = []
                for b in branches:
                    bid = b.get("branch_id") or "default"
                    expr = b.get("expression", "")
                    if bid == "default":
                        branch_results.append(
                            {"branch_id": bid, "expression": "default", "matched": None}
                        )
                        continue
                    hit = eval_expression(expr, state)
                    branch_results.append({"branch_id": bid, "expression": expr, "matched": hit})
                    if hit and not matched:
                        chosen = bid
                        matched = True
                for item in branch_results:
                    if item["branch_id"] == "default":
                        item["matched"] = not matched
                payload = {"branch": chosen, "branch_results": branch_results}
                emit(
                    {
                        "type": "trace",
                        "node": nid,
                        "node_type": ntype,
                        "detail": {"branch": chosen, "branch_results": branch_results},
                    }
                )
                result = _merge(state, nid, payload)

            elif ntype == "code_python":
                inputs = resolve_inputs(cfg, state)
                out = await runtime.run_code(
                    cfg.get("code", "def main(inputs):\n    return {}"),
                    inputs if isinstance(inputs, dict) else {"value": inputs},
                    int(cfg.get("timeout_sec", 5)),
                )
                payload = {"result": out}
                for out_var in cfg.get("outputs") or []:
                    out_name = str(out_var.get("name") or "").strip()
                    if out_name and out_name != "result":
                        payload[out_name] = out
                        break
                emit({"type": "trace", "node": nid, "node_type": ntype, "detail": {"result": out}})
                result = _merge(state, nid, payload)

            elif ntype == "tool_call":
                params = resolve_value(cfg.get("params", {}), state)
                out = await runtime.call_tool(
                    str(cfg.get("tool_id", "")), params if isinstance(params, dict) else {}
                )
                payload = {"result": out}
                emit(
                    {
                        "type": "trace",
                        "node": nid,
                        "node_type": ntype,
                        "detail": {
                            "tool": out.get("tool_name"),
                            "row_count": out.get("row_count"),
                            "credential_status": out.get("credential_status"),
                        },
                    }
                )
                result = _merge(state, nid, payload)

            elif ntype == "llm":
                local_vars = resolve_inputs(cfg, state)
                system_prompt = render_template(cfg.get("system_prompt", ""), state, local_vars)
                user_prompt = render_template(
                    cfg.get("user_prompt", "{{start.query}}"), state, local_vars
                )
                # 汇总上游检索片段用于本地 Mock 生成与来源标注
                chunks: list[dict] = []
                for out in state.get("outputs", {}).values():
                    if isinstance(out, dict) and out.get("chunks"):
                        chunks.extend(out["chunks"])
                mock_answer = _build_mock_answer(chunks, state.get("query", ""))
                messages = [
                    {"role": "system", "content": system_prompt or "你是企业知识问答助手。"},
                    {"role": "user", "content": user_prompt},
                ]
                node_model = cfg.get("model_id") or cfg.get("model_tier")
                # 节点未显式选择（auto_route）时跟随智能体级模型设置
                model_id = (
                    runtime.default_model_id
                    if not node_model or node_model == "auto_route"
                    else str(node_model)
                )
                summary: dict[str, Any] = {}
                async for evt in runtime.llm_events(
                    query=state.get("query", ""),
                    messages=messages,
                    mock_answer=mock_answer,
                    target_id=None,
                    model_id=model_id,
                ):
                    if evt["type"] == "token":
                        emit({"type": "token", "node": nid, "text": evt["text"]})
                    elif evt["type"] == "summary":
                        summary = evt
                payload = {
                    "text": summary.get("text", ""),
                    "route_target": summary.get("route_target"),
                    "route_reason": summary.get("route_reason"),
                    "forced_local": summary.get("forced_local", False),
                    "pii_masked": summary.get("pii_masked", False),
                    "model_name": summary.get("model_name"),
                    "prompt_tokens": summary.get("prompt_tokens", 0),
                    "completion_tokens": summary.get("completion_tokens", 0),
                }
                for out_var in cfg.get("outputs") or []:
                    out_name = str(out_var.get("name") or "").strip()
                    if out_name:
                        payload[out_name] = summary.get("text", "")
                        break
                emit(
                    {
                        "type": "trace",
                        "node": nid,
                        "node_type": ntype,
                        "detail": {
                            "route_target": summary.get("route_target"),
                            "route_reason": summary.get("route_reason"),
                            "forced_local": summary.get("forced_local", False),
                            "pii_masked": summary.get("pii_masked", False),
                            "requested_model": summary.get("requested_model"),
                            "model_name": summary.get("model_name"),
                            "prompt_tokens": summary.get("prompt_tokens", 0),
                            "completion_tokens": summary.get("completion_tokens", 0),
                            "model": "local_vllm" if summary.get("route_target") == "local_vllm" else "cloud_api",
                        },
                    }
                )
                result = _merge(state, nid, payload)
                result["route"] = summary.get("route_target")
                result["route_reason"] = summary.get("route_reason")
                result["forced_local"] = summary.get("forced_local", False)
                result["pii_masked"] = summary.get("pii_masked", False)

            elif ntype == "assign":
                variables = dict(state.get("variables", {}))
                for key, tpl in (cfg.get("assignments") or {}).items():
                    variables[key] = resolve_value(tpl, state)
                extra["variables"] = variables
                payload = {"assigned": list((cfg.get("assignments") or {}).keys())}
                result = _merge(state, nid, payload)
                result["variables"] = variables

            elif ntype == "input":
                local_vars = resolve_inputs(cfg, state)
                if not local_vars:
                    # 未配置映射时，透传开始节点声明的全部输入
                    local_vars = {
                        k: v
                        for k, v in (state.get("inputs") or {}).items()
                        if k != "__sys__"
                    }
                result = _merge(state, nid, local_vars)

            elif ntype == "output":
                local_vars = resolve_inputs(cfg, state)
                text = render_template(cfg.get("message_template", ""), state, local_vars)
                if (
                    text
                    and cfg.get("role", "status") == "status"
                    and cfg.get("append_newline", True)
                ):
                    text = text + "\n"
                if text:
                    # 立即推送到对话流，用于「正在查询…」等过程提示
                    emit({"type": "token", "node": nid, "text": text})
                result = _merge(state, nid, {"content": text})
                if cfg.get("is_final"):
                    result["reply"] = text

            elif ntype == "reply":
                local_vars = resolve_inputs(cfg, state)
                bound = local_vars.get("content")
                if bound:
                    content = to_text(bound)
                else:
                    content = render_template(cfg.get("content_template", ""), state, local_vars)
                citations: list[dict] = []
                src = cfg.get("attach_citations_from")
                if src:
                    citations = state.get("outputs", {}).get(src, {}).get("citations", [])
                if cfg.get("record_knowledge_gap") and runtime.allow_gap_write:
                    reason = "no_hit"
                    kb_id = None
                    for out in state.get("outputs", {}).values():
                        if isinstance(out, dict) and out.get("hit_status") == "miss":
                            reason = out.get("reason") or "no_hit"
                            kb_id = out.get("kb_id")
                            if not kb_id:
                                cs = out.get("chunks") or out.get("deprecated_chunks") or []
                                kb_id = cs[0].get("kb_id") if cs and isinstance(cs[0], dict) else None
                    await runtime.record_gap(kb_id, reason, state.get("query", ""))
                    emit({"type": "trace", "node": nid, "node_type": ntype, "detail": {"record_knowledge_gap": True, "reason": reason}})
                payload = {"content": content, "citations": citations}
                for out_var in cfg.get("outputs") or []:
                    out_name = str(out_var.get("name") or "").strip()
                    if out_name and out_name != "content":
                        payload[out_name] = content
                        break
                result = _merge(state, nid, payload)
                result["reply"] = content
                result["citations"] = citations

            else:  # end 或未知节点
                payload = {}
                if ntype == "end":
                    local_vars = resolve_inputs(cfg, state)
                    bound = local_vars.get("content")
                    content = (
                        to_text(bound)
                        if bound
                        else render_template(cfg.get("output_template", ""), state, local_vars)
                    )
                    payload["content"] = content
                    for out_var in cfg.get("outputs") or []:
                        out_name = str(out_var.get("name") or "").strip()
                        if out_name and out_name != "content":
                            payload[out_name] = content
                            break
                    if cfg.get("attach_citations"):
                        for out in state.get("outputs", {}).values():
                            if isinstance(out, dict) and out.get("citations"):
                                payload["citations"] = out["citations"]
                                break
                result = _merge(state, nid, payload)
                if payload.get("content"):
                    result["reply"] = payload["content"]
                    result["citations"] = payload.get("citations", [])

            if extra:
                result.update(extra)
            return result

        async def _fn(state: GraphState) -> dict:
            started = time.perf_counter()
            inputs_snapshot = _node_inputs(ntype, cfg, state)
            emit(
                {
                    "type": "node_start",
                    "node": nid,
                    "node_type": ntype,
                    "label": node_label(ntype),
                    "status": "running",
                    "inputs": inputs_snapshot,
                }
            )
            try:
                result = await _exec(state)
            except Exception as exc:  # noqa: BLE001
                emit(
                    {
                        "type": "node_error",
                        "node": nid,
                        "node_type": ntype,
                        "status": "failed",
                        "duration_ms": _ms(started),
                        "inputs": inputs_snapshot,
                        "error_msg": str(exc),
                    }
                )
                raise
            payload = (result or {}).get("outputs", {}).get(nid, {})
            emit(
                {
                    "type": "node_end",
                    "node": nid,
                    "node_type": ntype,
                    "status": "success",
                    "duration_ms": _ms(started),
                    "inputs": inputs_snapshot,
                    "outputs": _compact_outputs(payload if isinstance(payload, dict) else {}),
                }
            )
            return result

        return _fn

    start_id = None
    for node in nodes:
        graph.add_node(node["id"], make_node(node))
        if node["type"] == "start" and start_id is None:
            start_id = node["id"]
    if not start_id:
        start_id = nodes[0]["id"]
    graph.set_entry_point(start_id)

    for edge in edges:
        src, tgt = edge.get("source"), edge.get("target")
        if src not in node_map or not tgt:
            continue
        if node_map[src]["type"] == "condition":
            continue
        graph.add_edge(src, tgt)

    for cid, mapping in cond_edges.items():
        for branch in cond_branches.get(cid, []):
            mapping.setdefault(branch, END)

        def router(state: GraphState, _cid=cid) -> str:
            return state.get("outputs", {}).get(_cid, {}).get("branch", "default")

        graph.add_conditional_edges(cid, router, mapping)

    return graph.compile()


# ---------------------------------------------------------------------------
# DeepAgent（自主规划）编译器
# ---------------------------------------------------------------------------
def build_deep_agent_graph(dsl: dict, runtime: AgentRuntime):
    max_steps = int(dsl.get("max_steps", 10))
    allowed_kb_ids = dsl.get("allowed_kb_ids", [])
    allowed_tool_ids = dsl.get("allowed_tool_ids", [])
    instruction = dsl.get("system_instruction", "拆解任务并逐步收集依据，最后给出带引用的结论。")

    graph = StateGraph(GraphState)

    async def plan(state: GraphState) -> dict:
        started = time.perf_counter()
        emit({"type": "node_start", "node": "plan", "node_type": "llm", "label": "任务拆解"})
        query = state.get("query", "")
        sub_tasks = [
            f"明确任务目标与约束：{query[:60]}",
            "检索授权知识库中的有效依据",
            "核对引用来源并归纳结论",
        ]
        if any(k in query for k in ("库存", "合同", "ERP", "CRM")) and allowed_tool_ids:
            sub_tasks.insert(2, "调用授权内部工具获取业务数据")
        emit({"type": "trace", "node": "plan", "node_type": "llm", "detail": {"plan": sub_tasks, "instruction": instruction}})
        outputs = dict(state.get("outputs", {}))
        outputs["plan"] = {"plan": sub_tasks}
        emit({"type": "node_end", "node": "plan", "node_type": "llm", "latency_ms": int((time.perf_counter() - started) * 1000)})
        return {"outputs": outputs, "steps": 0}

    async def act(state: GraphState) -> dict:
        started = time.perf_counter()
        emit({"type": "node_start", "node": "act", "node_type": "kb_retrieve", "label": "自主执行"})
        outputs = dict(state.get("outputs", {}))
        step = int(state.get("steps", 0)) + 1
        res = await runtime.retrieve(
            state.get("query", ""), allowed_kb_ids, 5, None
        )
        merged_chunks = list(outputs.get("act", {}).get("chunks", [])) + res["chunks"]
        citations = res["citations"]
        if citations:
            emit({"type": "citation", "node": "act", "citations": citations})
        tool_result = None
        if allowed_tool_ids and any(k in state.get("query", "") for k in ("库存", "合同", "ERP", "CRM")):
            try:
                tool_result = await runtime.call_tool(str(allowed_tool_ids[0]), {})
            except AppError:
                tool_result = None
        outputs["act"] = {
            "chunks": merged_chunks,
            "citations": citations,
            "hit_status": res["hit_status"],
            "reason": res["reason"],
            "tool_result": tool_result,
        }
        emit(
            {
                "type": "trace",
                "node": "act",
                "node_type": "kb_retrieve",
                "detail": {"step": step, "hit_count": len(res["chunks"]), "tool_used": bool(tool_result)},
            }
        )
        emit({"type": "node_end", "node": "act", "node_type": "kb_retrieve", "latency_ms": int((time.perf_counter() - started) * 1000)})
        return {"outputs": outputs, "steps": step, "citations": state.get("citations", []) + citations}

    async def reflect(state: GraphState) -> dict:
        started = time.perf_counter()
        emit({"type": "node_start", "node": "reflect", "node_type": "condition", "label": "反思校验"})
        outputs = dict(state.get("outputs", {}))
        act = outputs.get("act", {})
        enough = bool(act.get("chunks")) and len(act.get("chunks", [])) >= 2
        should_continue = (not enough) and int(state.get("steps", 0)) < max_steps
        outputs["reflect"] = {"decision": "act" if should_continue else "answer", "enough": enough}
        emit({"type": "trace", "node": "reflect", "node_type": "condition", "detail": outputs["reflect"]})
        emit({"type": "node_end", "node": "reflect", "node_type": "condition", "latency_ms": int((time.perf_counter() - started) * 1000)})
        return {"outputs": outputs}

    async def answer(state: GraphState) -> dict:
        started = time.perf_counter()
        emit({"type": "node_start", "node": "answer", "node_type": "llm", "label": "汇总答复"})
        act = state.get("outputs", {}).get("act", {})
        chunks = act.get("chunks", [])
        mock_answer = _build_mock_answer(chunks, state.get("query", ""))
        messages = [
            {"role": "system", "content": instruction},
            {"role": "user", "content": state.get("query", "")},
        ]
        summary: dict[str, Any] = {}
        async for evt in runtime.llm_events(
            query=state.get("query", ""),
            messages=messages,
            mock_answer=mock_answer,
            target_id=None,
            model_id=runtime.default_model_id,
        ):
            if evt["type"] == "token":
                emit({"type": "token", "node": "answer", "text": evt["text"]})
            elif evt["type"] == "summary":
                summary = evt
        outputs = dict(state.get("outputs", {}))
        outputs["answer"] = {
            "text": summary.get("text", ""),
            "route_target": summary.get("route_target"),
            "route_reason": summary.get("route_reason"),
            "forced_local": summary.get("forced_local", False),
            "pii_masked": summary.get("pii_masked", False),
        }
        emit(
            {
                "type": "trace",
                "node": "answer",
                "node_type": "llm",
                "detail": {
                    "route_target": summary.get("route_target"),
                    "route_reason": summary.get("route_reason"),
                    "forced_local": summary.get("forced_local", False),
                    "pii_masked": summary.get("pii_masked", False),
                    "model_name": summary.get("model_name"),
                    "steps": state.get("steps", 0),
                },
            }
        )
        emit({"type": "node_end", "node": "answer", "node_type": "llm", "latency_ms": int((time.perf_counter() - started) * 1000)})
        return {
            "outputs": outputs,
            "reply": summary.get("text", ""),
            "citations": act.get("citations", []),
            "route": summary.get("route_target"),
            "route_reason": summary.get("route_reason"),
            "forced_local": summary.get("forced_local", False),
            "pii_masked": summary.get("pii_masked", False),
        }

    graph.add_node("plan", plan)
    graph.add_node("act", act)
    graph.add_node("reflect", reflect)
    graph.add_node("answer", answer)
    graph.set_entry_point("plan")
    graph.add_edge("plan", "act")
    graph.add_edge("act", "reflect")
    graph.add_conditional_edges(
        "reflect",
        lambda s: s.get("outputs", {}).get("reflect", {}).get("decision", "answer"),
        {"act": "act", "answer": "answer"},
    )
    graph.add_edge("answer", END)
    return graph.compile()
