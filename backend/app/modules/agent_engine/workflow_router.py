from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.config import settings
from app.core.database import SessionLocal, get_db
from app.core.deps import UserContext, get_current_user
from app.modules.ai_gateway import billing_service as billing
from app.core.response import AppError, ok
from app.db.models import Tool, Workflow, WorkflowTestSet
from app.modules.agent_engine.engine import AgentRuntime, build_workflow_graph
from app.modules.agent_engine.router import _kb_ids_from_dsl
from app.modules.agent_engine.templates import empty_workflow_dsl
from app.modules.ai_gateway.service import ai_gateway, decide_route
from app.modules.dms_kb.retrieval import get_kb_max_classification
from app.modules.dms_kb.router import _visible_kbs

router = APIRouter(prefix="/api/v1/workflows", tags=["M5 工作流画布"])


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    dsl: dict | None = None


class WorkflowUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    dsl: dict | None = None


class TestRunRequest(BaseModel):
    query: str = Field(min_length=1)
    inputs: dict[str, Any] = Field(default_factory=dict)
    dsl: dict | None = None


class TestSetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    inputs_json: dict[str, Any] = Field(default_factory=dict)
    expected_keywords: list[str] = Field(default_factory=list)


class TestSetUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    inputs_json: dict[str, Any] | None = None
    expected_keywords: list[str] | None = None


class WorkflowGenerateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    requirement: str = Field(min_length=2, max_length=2000)


class WorkflowDraftSchema(BaseModel):
    name: str = ""
    description: str = ""
    nodes: list[dict] = Field(default_factory=list)
    edges: list[dict] = Field(default_factory=list)


ALLOWED_NODE_TYPES = {
    "start", "kb_retrieve", "condition", "llm", "code_python", "tool_call", "reply", "end",
}
_NODE_LABELS = {
    "start": "开始", "kb_retrieve": "知识检索", "condition": "条件判断", "llm": "大模型",
    "code_python": "代码处理", "tool_call": "工具调用", "reply": "回复", "end": "结束",
}
_CLEARANCE_RANK = {"public": 0, "internal": 1, "confidential": 2}

WORKFLOW_SYSTEM_PROMPT = (
    "你是企业工作流编排助手。根据用户需求输出一个 JSON 对象（不要解释文字、不要输出 position 坐标）：\n"
    '{"name":"工作流名称","description":"简介","nodes":[...],"edges":[...]}\n'
    "节点协议：\n"
    "- 仅允许类型：start、kb_retrieve、condition、llm、code_python、tool_call、reply、end。\n"
    "- 每个节点：{\"id\":\"唯一英文id\",\"type\":\"类型\",\"label\":\"语义化中文名\",\"config\":{...}}。\n"
    "- 变量引用统一用 { \"value_type\": \"ref\", \"ref_node_id\": \"上游节点id\", \"ref_field\": \"字段\" }，"
    "引用节点必须是当前节点的上游；系统变量用 ref_node_id=\"sys\"。\n"
    "- kb_retrieve.config：{query:引用, kb_ids:[候选库id], top_k:5, score_threshold:0.55}；"
    "其输出固定为 outputList 与 hit_status（valid/miss）。\n"
    "- condition.config.branches：[{branch_id:\"命中\",expression:\"kb_1.hit_status == 'valid'\"},"
    "{branch_id:\"default\",expression:\"default\"}]；必须有 default 分支；"
    "从 condition 出发的每条边要用 sourceHandle 等于对应 branch_id。\n"
    "- llm.config：{inputs:[{name,type,value:引用}], system_prompt, user_prompt, outputs:[{name,type}]}；"
    "user_prompt 用 {{局部变量名}} 或 {{node.field}}。\n"
    "- tool_call.config：{tool_id:候选工具id, params:{...}}；只能使用候选中的工具 id。\n"
    "- reply.config：{content_template:\"{{llm_1.output}}\", attach_citations_from:\"kb_1\"}；"
    "无命中分支可用 {content_template:\"未找到...\", record_knowledge_gap:true}。\n"
    "- edges：[{source,target}]（condition 出边额外带 sourceHandle）。\n"
    "- 必须有且只有 1 个 start 与 1 个 end，图必须无环，所有节点从 start 可达。\n"
    "示例（仅结构与变量写法参考，id/库请按候选替换）：\n"
    '{"name":"制度问答","description":"检索制度并审核",'
    '"nodes":['
    '{"id":"start","type":"start","label":"用户提问","config":{"inputs":[{"name":"query","type":"string","required":true}]}},'
    '{"id":"kb_1","type":"kb_retrieve","label":"制度库检索","config":{"query":{"value_type":"ref","ref_node_id":"start","ref_field":"query"},"kb_ids":["候选库id"],"top_k":5,"score_threshold":0.55}},'
    '{"id":"cond_1","type":"condition","label":"是否命中","config":{"branches":[{"branch_id":"hit","expression":"kb_1.hit_status == \'valid\'"},{"branch_id":"default","expression":"default"}]}},'
    '{"id":"llm_1","type":"llm","label":"合规审核","config":{"inputs":[{"name":"chunks","type":"array","value":{"value_type":"ref","ref_node_id":"kb_1","ref_field":"outputList"}},{"name":"question","type":"string","value":{"value_type":"ref","ref_node_id":"start","ref_field":"query"}}],"system_prompt":"仅依据检索内容作答","user_prompt":"问题：{{question}}\\n资料：{{chunks}}","outputs":[{"name":"output","type":"string"}]}},'
    '{"id":"reply_hit","type":"reply","label":"命中回复","config":{"content_template":"{{llm_1.output}}","attach_citations_from":"kb_1"}},'
    '{"id":"reply_miss","type":"reply","label":"拒答","config":{"content_template":"未找到可依据的有效资料，已登记知识缺口。","record_knowledge_gap":true}},'
    '{"id":"end","type":"end","label":"结束","config":{}}'
    '],"edges":[{"source":"start","target":"kb_1"},{"source":"kb_1","target":"cond_1"},'
    '{"source":"cond_1","sourceHandle":"hit","target":"llm_1"},{"source":"cond_1","sourceHandle":"default","target":"reply_miss"},'
    '{"source":"llm_1","target":"reply_hit"},{"source":"reply_hit","target":"end"},{"source":"reply_miss","target":"end"}]}'
)


def _iter_refs(obj: Any) -> list[dict]:
    refs: list[dict] = []
    if isinstance(obj, dict):
        if obj.get("value_type") == "ref" and obj.get("ref_node_id"):
            refs.append(obj)
        for v in obj.values():
            refs.extend(_iter_refs(v))
    elif isinstance(obj, list):
        for v in obj:
            refs.extend(_iter_refs(v))
    return refs


def _extract_json_obj(text: str) -> dict | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def validate_and_fix_dsl(
    dsl: Any, allowed_kb_ids: set[str], allowed_tool_ids: set[str]
) -> tuple[dict, list[str]]:
    """图结构安检：唯一 start/end、连线与引用存在且在上游、DAG、白名单过滤、条件分支对应。"""
    errors: list[str] = []
    if not isinstance(dsl, dict):
        return {"dsl_version": "3.0", "mode": "workflow", "nodes": [], "edges": []}, ["DSL 不是 JSON 对象"]

    nodes: list[dict] = []
    seen: set[str] = set()
    for n in dsl.get("nodes") or []:
        if not isinstance(n, dict):
            continue
        nid, ntype = n.get("id"), n.get("type")
        if not nid or not ntype:
            errors.append("存在缺少 id 或 type 的节点")
            continue
        nid = str(nid)
        if ntype not in ALLOWED_NODE_TYPES:
            errors.append(f"未知节点类型 {ntype}")
            continue
        if nid in seen:
            errors.append(f"重复节点 id {nid}")
            continue
        seen.add(nid)
        cfg = n.get("config") if isinstance(n.get("config"), dict) else {}
        nodes.append(
            {
                "id": nid,
                "type": ntype,
                "label": str(n.get("label") or _NODE_LABELS.get(ntype, ntype)),
                "config": cfg,
            }
        )

    ids = {n["id"] for n in nodes}
    starts = [n for n in nodes if n["type"] == "start"]
    ends = [n for n in nodes if n["type"] == "end"]
    if len(starts) != 1:
        errors.append(f"必须有且只有 1 个 start（当前 {len(starts)}）")
    if len(ends) != 1:
        errors.append(f"必须有且只有 1 个 end（当前 {len(ends)}）")

    edges: list[dict] = []
    for e in dsl.get("edges") or []:
        if not isinstance(e, dict):
            continue
        src, tgt = e.get("source"), e.get("target")
        if src not in ids or tgt not in ids:
            errors.append(f"连线引用了不存在的节点：{src}->{tgt}")
            continue
        item = {"source": src, "target": tgt}
        if e.get("sourceHandle"):
            item["sourceHandle"] = e["sourceHandle"]
        edges.append(item)

    # Kahn 拓扑排序判环
    indeg = {i: 0 for i in ids}
    adj = {i: [] for i in ids}
    for e in edges:
        adj[e["source"]].append(e["target"])
        indeg[e["target"]] += 1
    queue = [i for i, d in indeg.items() if d == 0]
    visited = 0
    while queue:
        u = queue.pop()
        visited += 1
        for v in adj[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                queue.append(v)
    if visited != len(ids):
        errors.append("检测到环路：工作流必须是有向无环图")

    rev = {i: [] for i in ids}
    for e in edges:
        rev[e["target"]].append(e["source"])

    def ancestors(nid: str) -> set[str]:
        found: set[str] = set()
        stack = list(rev[nid])
        while stack:
            x = stack.pop()
            if x in found:
                continue
            found.add(x)
            stack.extend(rev[x])
        return found

    for n in nodes:
        for ref in _iter_refs(n["config"]):
            rid = str(ref.get("ref_node_id"))
            if rid == "sys":
                continue
            if rid not in ids:
                errors.append(f"节点 {n['id']} 引用了不存在的上游节点 {rid}")
            elif rid not in ancestors(n["id"]):
                errors.append(f"节点 {n['id']} 的变量引用 {rid} 不是其上游节点")

    for n in nodes:
        cfg = n["config"]
        if n["type"] == "kb_retrieve":
            cfg["kb_ids"] = [str(x) for x in (cfg.get("kb_ids") or []) if str(x) in allowed_kb_ids]
        if n["type"] == "tool_call":
            tid = str(cfg.get("tool_id") or "")
            if tid and tid not in allowed_tool_ids:
                errors.append(f"节点 {n['id']} 引用了无权工具 {tid}")
                cfg["tool_id"] = None
        if n["type"] == "condition":
            branches = [b for b in (cfg.get("branches") or []) if isinstance(b, dict)]
            branch_ids = [str(b.get("branch_id")) for b in branches if b.get("branch_id")]
            if "default" not in branch_ids:
                errors.append(f"条件节点 {n['id']} 缺少 default 分支")
            for e in edges:
                if e["source"] != n["id"]:
                    continue
                handle = e.get("sourceHandle")
                if not handle:
                    errors.append(f"条件节点 {n['id']} 的连线缺少 sourceHandle")
                elif handle not in branch_ids:
                    errors.append(f"条件节点 {n['id']} 的 sourceHandle {handle} 与分支不匹配")

    if isinstance(dsl.get("allowed_kb_ids"), list):
        dsl["allowed_kb_ids"] = [
            str(x) for x in dsl["allowed_kb_ids"] if str(x) in allowed_kb_ids
        ]
    if isinstance(dsl.get("allowed_tool_ids"), list):
        dsl["allowed_tool_ids"] = [
            str(x) for x in dsl["allowed_tool_ids"] if str(x) in allowed_tool_ids
        ]

    fixed: dict[str, Any] = {"dsl_version": "3.0", "mode": "workflow", "nodes": nodes, "edges": edges}
    if isinstance(dsl.get("variables"), list):
        fixed["variables"] = dsl["variables"]
    return fixed, errors


def auto_layout(dsl: dict) -> dict:
    """按 BFS 拓扑层级自动排版：x=80+layer*300，同层 y=120+row*170。"""
    nodes = dsl.get("nodes") or []
    edges = dsl.get("edges") or []
    adj: dict[str, list[str]] = {n["id"]: [] for n in nodes}
    for e in edges:
        adj.setdefault(e["source"], []).append(e["target"])
    starts = [n["id"] for n in nodes if n["type"] == "start"]
    layer: dict[str, int] = {}
    if starts:
        layer[starts[0]] = 0
        queue = [starts[0]]
        while queue:
            u = queue.pop(0)
            for v in adj.get(u, []):
                if v not in layer:
                    layer[v] = layer[u] + 1
                    queue.append(v)
    max_layer = max(layer.values()) if layer else 0
    for n in nodes:
        if n["id"] not in layer:
            max_layer += 1
            layer[n["id"]] = max_layer
    rows: dict[int, int] = {}
    for n in nodes:
        lv = layer[n["id"]]
        row = rows.get(lv, 0)
        n["position"] = {"x": 80 + lv * 300, "y": 120 + row * 170}
        rows[lv] = row + 1
    return dsl


def _fallback_workflow_dsl(requirement: str, kbs: list, tools: list) -> dict:
    name = (requirement.strip()[:14] or "AI 工作流").strip()
    kb_ids = [str(k.id) for k in kbs][:1]
    return {
        "name": name,
        "description": requirement.strip()[:120],
        "nodes": [
            {"id": "start", "type": "start", "label": "用户提问",
             "config": {"inputs": [{"name": "query", "type": "string", "required": True}]}},
            {"id": "kb_1", "type": "kb_retrieve", "label": "知识库检索",
             "config": {"query": {"value_type": "ref", "ref_node_id": "start", "ref_field": "query"},
                        "kb_ids": kb_ids, "top_k": 5, "score_threshold": 0.55}},
            {"id": "cond_1", "type": "condition", "label": "是否命中",
             "config": {"branches": [
                 {"branch_id": "hit", "expression": "kb_1.hit_status == 'valid'"},
                 {"branch_id": "default", "expression": "default"},
             ]}},
            {"id": "llm_1", "type": "llm", "label": "生成回答",
             "config": {
                 "inputs": [
                     {"name": "chunks", "type": "array",
                      "value": {"value_type": "ref", "ref_node_id": "kb_1", "ref_field": "outputList"}},
                     {"name": "question", "type": "string",
                      "value": {"value_type": "ref", "ref_node_id": "start", "ref_field": "query"}},
                 ],
                 "system_prompt": "仅依据检索内容作答，无命中严格拒答。",
                 "user_prompt": "问题：{{question}}\n检索片段：{{chunks}}",
                 "outputs": [{"name": "output", "type": "string"}],
             }},
            {"id": "reply_hit", "type": "reply", "label": "命中回复",
             "config": {"content_template": "{{llm_1.output}}", "attach_citations_from": "kb_1"}},
            {"id": "reply_miss", "type": "reply", "label": "拒答并记录缺口",
             "config": {"content_template": "未在您有权查阅的有效资料中找到相关条款，已登记知识缺口。",
                        "record_knowledge_gap": True}},
            {"id": "end", "type": "end", "label": "结束", "config": {}},
        ],
        "edges": [
            {"source": "start", "target": "kb_1"},
            {"source": "kb_1", "target": "cond_1"},
            {"source": "cond_1", "sourceHandle": "hit", "target": "llm_1"},
            {"source": "cond_1", "sourceHandle": "default", "target": "reply_miss"},
            {"source": "llm_1", "target": "reply_hit"},
            {"source": "reply_hit", "target": "end"},
            {"source": "reply_miss", "target": "end"},
        ],
    }


def _wf_dict(wf: Workflow) -> dict:
    dsl = wf.dsl_json or {}
    return {
        "id": str(wf.id),
        "name": wf.name,
        "description": wf.description,
        "status": wf.status,
        "owner_id": str(wf.owner_id),
        "dept_id": str(wf.dept_id) if wf.dept_id else None,
        "node_count": len(dsl.get("nodes") or []),
        "edge_count": len(dsl.get("edges") or []),
        "dsl": dsl,
        "created_at": wf.created_at.isoformat() if wf.created_at else None,
        "updated_at": wf.updated_at.isoformat() if wf.updated_at else None,
    }


def _can_view(ctx: UserContext, wf: Workflow) -> bool:
    """草稿仅创建人/平台管理员可见；已发布工作流限同部门使用。"""
    if wf.owner_id == ctx.id or ctx.role == "platform_admin":
        return True
    if wf.status != "published":
        return False
    if ctx.is_hq_global_admin or wf.dept_id is None:
        return True
    return bool(ctx.dept_id and wf.dept_id == ctx.dept_id)


def _can_edit(ctx: UserContext, wf: Workflow) -> bool:
    return wf.owner_id == ctx.id or ctx.role == "platform_admin"


async def _get_workflow(db: AsyncSession, workflow_id: uuid.UUID, ctx: UserContext) -> Workflow:
    wf = await db.get(Workflow, workflow_id)
    if not wf:
        raise AppError("工作流不存在", code=404, status_code=404)
    if not _can_view(ctx, wf):
        raise AppError("无权访问该工作流（草稿仅创建人可见）", code=403, status_code=403)
    return wf


@router.get("")
async def list_workflows(
    scope: str = "mine",
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """scope=mine（默认，仅本人）/ importable（本人 + 他人已发布且本部门可用）/ all（平台管理员）。"""
    stmt = select(Workflow)
    if scope == "all":
        if ctx.role != "platform_admin":
            raise AppError("仅平台管理员可查看全部工作流", code=403, status_code=403)
    elif scope == "importable":
        public_cond = and_(
            Workflow.status == "published",
            or_(Workflow.dept_id.is_(None), Workflow.dept_id == ctx.dept_id),
        )
        stmt = stmt.where(or_(Workflow.owner_id == ctx.id, public_cond))
    else:
        stmt = stmt.where(Workflow.owner_id == ctx.id)
    rows = (await db.execute(stmt.order_by(Workflow.updated_at.desc()))).scalars().all()
    return ok([_wf_dict(w) for w in rows])


@router.post("")
async def create_workflow(
    body: WorkflowCreate,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if ctx.role not in ("platform_admin", "developer", "dept_admin"):
        raise AppError("仅开发者或管理员可创建工作流", code=403, status_code=403)
    dsl = body.dsl or empty_workflow_dsl(body.name)
    wf = Workflow(
        name=body.name,
        description=body.description,
        dsl_json=dsl,
        status="draft",
        owner_id=ctx.id,
        dept_id=ctx.dept_id,
    )
    db.add(wf)
    await db.commit()
    await db.refresh(wf)
    return ok(_wf_dict(wf))


@router.post("/ai-generate")
async def ai_generate_workflow(
    body: WorkflowGenerateRequest,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """自然语言生成工作流 DSL：安全候选注入 → 结构化生成 → 图安检(1 次纠错) → 自动排版落库。"""
    if ctx.role not in ("platform_admin", "developer", "dept_admin"):
        raise AppError("仅开发者或管理员可创建工作流", code=403, status_code=403)

    # 红线：候选资源仅取当前用户有权访问的知识库/工具，且只暴露元信息
    kbs = await _visible_kbs(db, ctx)
    tools = (await db.execute(select(Tool).order_by(Tool.created_at))).scalars().all()
    allowed_kb_ids = {str(k.id) for k in kbs}
    allowed_tool_ids = {str(t.id) for t in tools}

    fallback = _fallback_workflow_dsl(body.requirement, kbs, tools)
    mock_json = json.dumps(fallback, ensure_ascii=False)
    kb_payload = [
        {"id": str(k.id), "name": k.name, "description": (k.description or "")[:80],
         "classification": k.classification}
        for k in kbs
    ]
    tool_payload = [
        {"id": str(t.id), "name": t.name, "description": (t.data_scope_desc or "")[:80]}
        for t in tools
    ]
    kb_max = "public"
    for k in kbs:
        if _CLEARANCE_RANK.get(k.classification, 1) > _CLEARANCE_RANK.get(kb_max, 0):
            kb_max = k.classification

    user_prompt = (
        "用户需求：\n" + body.requirement
        + "\n\n候选知识库（kb_ids 只能从这里选）：\n" + json.dumps(kb_payload, ensure_ascii=False)
        + "\n\n候选工具（tool_id 只能从这里选）：\n" + json.dumps(tool_payload, ensure_ascii=False)
    )
    messages = [
        {"role": "system", "content": WORKFLOW_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    async def _generate(msgs: list[dict]) -> dict:
        res = await ai_gateway.draft(
            db, ctx, requirement=body.requirement, messages=msgs,
            schema=WorkflowDraftSchema, mock_json=mock_json, kb_max_classification=kb_max,
        )
        raw = res.get("data") if isinstance(res.get("data"), dict) else None
        if raw is None and res.get("text"):
            raw = _extract_json_obj(str(res.get("text") or ""))
        return raw or fallback

    raw = await _generate(messages)
    fixed, errors = validate_and_fix_dsl(raw, allowed_kb_ids, allowed_tool_ids)

    if errors:
        # 自动纠错重试 1 次
        retry_prompt = (
            "上一版工作流 DSL 未通过图结构校验，请修正后重新只输出完整 JSON。\n"
            "校验错误：\n- " + "\n- ".join(errors[:12])
            + "\n\n上一版 DSL：\n" + json.dumps(raw, ensure_ascii=False)[:4000]
        )
        raw2 = await _generate([
            {"role": "system", "content": WORKFLOW_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt + "\n\n" + retry_prompt},
        ])
        fixed2, errors2 = validate_and_fix_dsl(raw2, allowed_kb_ids, allowed_tool_ids)
        if not errors2:
            fixed, errors = fixed2, []
        else:
            errors = errors2

    if errors:
        raise AppError(
            "AI 生成的工作流未通过结构校验：" + "；".join(errors[:6]),
            code=422,
            status_code=422,
        )

    auto_layout(fixed)
    name = (body.name or raw.get("name") or "AI 工作流").strip()[:100]
    if not name:
        name = "AI 工作流"
    wf = Workflow(
        name=name,
        description=str(raw.get("description") or body.requirement)[:500],
        dsl_json=fixed,
        status="draft",
        owner_id=ctx.id,
        dept_id=ctx.dept_id,
    )
    db.add(wf)
    await db.commit()
    await db.refresh(wf)
    return ok(
        {
            "workflow_id": str(wf.id),
            "name": wf.name,
            "dsl_json": fixed,
            "node_count": len(fixed["nodes"]),
            "edge_count": len(fixed["edges"]),
        },
        message="已生成工作流草稿",
    )


@router.get("/{workflow_id}")
async def get_workflow(
    workflow_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return ok(_wf_dict(await _get_workflow(db, workflow_id, ctx)))


@router.put("/{workflow_id}")
async def update_workflow(
    workflow_id: uuid.UUID,
    body: WorkflowUpdate,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wf = await _get_workflow(db, workflow_id, ctx)
    if not _can_edit(ctx, wf):
        raise AppError("无权修改该工作流", code=403, status_code=403)
    if body.name:
        wf.name = body.name
    if body.description is not None:
        wf.description = body.description
    if body.dsl is not None:
        wf.dsl_json = body.dsl
    await db.commit()
    await db.refresh(wf)
    return ok(_wf_dict(wf))


@router.post("/{workflow_id}/publish")
async def publish_workflow(
    workflow_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wf = await _get_workflow(db, workflow_id, ctx)
    if not _can_edit(ctx, wf):
        raise AppError("无权发布该工作流", code=403, status_code=403)
    if not (wf.dsl_json or {}).get("nodes"):
        raise AppError("工作流尚无可发布节点", code=400, status_code=400)
    wf.status = "published"
    await db.commit()
    await db.refresh(wf)
    return ok(_wf_dict(wf), message="已发布")


@router.post("/{workflow_id}/test-run")
async def test_run(
    workflow_id: uuid.UUID,
    body: TestRunRequest,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wf = await _get_workflow(db, workflow_id, ctx)
    if not _can_edit(ctx, wf):
        raise AppError("无权试运行该工作流（仅创建人可调试）", code=403, status_code=403)
    dsl = body.dsl or wf.dsl_json or {}
    if not dsl.get("nodes"):
        raise AppError("工作流尚未配置任何节点", code=400, status_code=400)

    kb_ids = _kb_ids_from_dsl(dsl)
    kb_max = await get_kb_max_classification(db, kb_ids)

    # 预算硬拦截预检（生成器启动前拦截，保证返回 HTTP 429 而非 SSE error 事件）
    await billing.precheck_budget(db, ctx, target_id=str(wf.id))

    if settings.mock_local_gpu_down and decide_route(body.query, kb_max) == "local_vllm":
        async with SessionLocal() as audit_db:
            await write_audit(
                audit_db,
                action_type="llm_call",
                status="error",
                user=ctx,
                request={"query": body.query},
                response={"error": "local_gpu_down"},
                route_target="blocked_fail_closed",
                target_id=str(wf.id),
            )
            await audit_db.commit()
        raise AppError(
            "本地推理节点不可用，出于安全策略已阻断本次请求（禁止降级云端）",
            code=503,
            status_code=503,
        )

    runtime = AgentRuntime(ctx, kb_max, allow_gap_write=False)

    async def event_stream():
        yield _sse(
            {
                "type": "start",
                "workflow_id": str(wf.id),
                "kb_max_classification": kb_max,
                "mock_local_gpu_down": settings.mock_local_gpu_down,
            }
        )
        final: dict[str, Any] = {
            "reply": "",
            "citations": [],
            "route": None,
            "route_reason": None,
            "forced_local": False,
            "pii_masked": False,
        }
        try:
            graph = build_workflow_graph(dsl, runtime)
            initial = {
                "query": body.query,
                "inputs": {
                    **body.inputs,
                    "__sys__": {
                        "user_name": ctx.name,
                        "employee_no": ctx.employee_no,
                        "subsidiary_id": str(ctx.subsidiary_id) if ctx.subsidiary_id else "",
                        "dept_id": str(ctx.dept_id) if ctx.dept_id else "",
                        "clearance_level": ctx.clearance_level,
                    },
                },
                "outputs": {"start": {"query": body.query}},
                "variables": {},
                "citations": [],
                "steps": 0,
            }
            async for item in graph.astream(
                initial, stream_mode=["custom", "updates"], config={"recursion_limit": 64}
            ):
                if not isinstance(item, tuple):
                    continue
                mode, chunk = item
                if mode == "custom" and isinstance(chunk, dict):
                    yield _sse(chunk)
                elif mode == "updates" and isinstance(chunk, dict):
                    for _node, update in chunk.items():
                        if not isinstance(update, dict):
                            continue
                        if update.get("reply"):
                            final["reply"] = update["reply"]
                        if update.get("citations"):
                            final["citations"] = update["citations"]
                        if update.get("route"):
                            final["route"] = update["route"]
                        if update.get("route_reason"):
                            final["route_reason"] = update["route_reason"]
                        if "forced_local" in update:
                            final["forced_local"] = bool(update.get("forced_local"))
                        if "pii_masked" in update:
                            final["pii_masked"] = bool(update.get("pii_masked"))
            yield _sse({"type": "done", **final})
        except AppError as exc:
            yield _sse({"type": "error", "message": exc.message, "code": exc.code})
            yield _sse({"type": "done", **final})
        except Exception as exc:  # noqa: BLE001
            yield _sse({"type": "error", "message": f"工作流执行异常：{exc}", "code": 500})
            yield _sse({"type": "done", **final})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _test_set_dict(ts: WorkflowTestSet) -> dict:
    return {
        "id": str(ts.id),
        "workflow_id": str(ts.workflow_id),
        "name": ts.name,
        "description": ts.description,
        "inputs_json": ts.inputs_json or {},
        "expected_keywords": ts.expected_keywords or [],
        "created_by": str(ts.created_by),
        "created_at": ts.created_at.isoformat() if ts.created_at else None,
        "updated_at": ts.updated_at.isoformat() if ts.updated_at else None,
    }


def _clean_keywords(raw: list[str] | None) -> list[str]:
    return [str(k).strip() for k in (raw or []) if str(k).strip()]


@router.post("/{workflow_id}/evaluate")
async def evaluate_workflow(
    workflow_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """L-06 评测报告：批量跑该工作流全部测试集，输出通过率与失败明细（黄金集回归基线）。"""
    wf = await _get_workflow(db, workflow_id, ctx)
    if not _can_edit(ctx, wf):
        raise AppError("无权评测该工作流", code=403, status_code=403)
    dsl = wf.dsl_json or {}
    if not dsl.get("nodes"):
        raise AppError("工作流尚未配置任何节点", code=400, status_code=400)
    sets = (
        await db.execute(
            select(WorkflowTestSet)
            .where(WorkflowTestSet.workflow_id == workflow_id)
            .order_by(WorkflowTestSet.created_at)
            .limit(50)
        )
    ).scalars().all()
    if not sets:
        raise AppError("该工作流尚无测试集，请先在测试集页签添加用例", code=400, status_code=400)

    kb_ids = _kb_ids_from_dsl(dsl)
    kb_max = await get_kb_max_classification(db, kb_ids)
    await billing.precheck_budget(db, ctx, target_id=str(wf.id))
    runtime = AgentRuntime(ctx, kb_max, allow_gap_write=False)
    graph = build_workflow_graph(dsl, runtime)

    results = []
    passed = 0
    for ts in sets:
        inputs = dict(ts.inputs_json or {})
        query = str(inputs.pop("query", None) or ts.name)
        reply = ""
        error = None
        try:
            initial = {
                "query": query,
                "inputs": {
                    **inputs,
                    "__sys__": {
                        "user_name": ctx.name,
                        "employee_no": ctx.employee_no,
                        "subsidiary_id": str(ctx.subsidiary_id) if ctx.subsidiary_id else "",
                        "dept_id": str(ctx.dept_id) if ctx.dept_id else "",
                        "clearance_level": ctx.clearance_level,
                    },
                },
                "outputs": {"start": {"query": query}},
                "variables": {},
                "citations": [],
                "steps": 0,
            }
            async for item in graph.astream(
                initial, stream_mode=["updates"], config={"recursion_limit": 64}
            ):
                if not isinstance(item, tuple):
                    continue
                _mode, chunk = item
                if isinstance(chunk, dict):
                    for _node, update in chunk.items():
                        if isinstance(update, dict) and update.get("reply"):
                            reply = update["reply"]
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
        keywords = _clean_keywords(ts.expected_keywords)
        missing = [k for k in keywords if k not in reply] if keywords else []
        case_ok = error is None and (not keywords or not missing)
        passed += 1 if case_ok else 0
        results.append(
            {
                "test_set_id": str(ts.id),
                "name": ts.name,
                "passed": case_ok,
                "error": error,
                "missing_keywords": missing,
                "reply_preview": (reply[:120] + "…") if len(reply) > 120 else reply,
            }
        )

    report = {
        "workflow_id": str(wf.id),
        "workflow_name": wf.name,
        "total": len(results),
        "passed": passed,
        "pass_rate": round(passed / len(results) * 100, 1),
        "evaluated_by": ctx.name,
        "results": results,
    }
    await write_audit(
        db,
        action_type="workflow_evaluate",
        user=ctx,
        target_id=str(wf.id),
        request={"test_set_count": len(results)},
        response={"pass_rate": report["pass_rate"]},
    )
    await db.commit()
    return ok(report)


async def _get_test_set(
    db: AsyncSession, workflow_id: uuid.UUID, test_set_id: uuid.UUID
) -> WorkflowTestSet:
    ts = await db.get(WorkflowTestSet, test_set_id)
    if not ts or ts.workflow_id != workflow_id:
        raise AppError("测试集不存在", code=404, status_code=404)
    return ts


@router.get("/{workflow_id}/test-sets")
async def list_test_sets(
    workflow_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_workflow(db, workflow_id, ctx)
    rows = (
        await db.execute(
            select(WorkflowTestSet)
            .where(WorkflowTestSet.workflow_id == workflow_id)
            .order_by(WorkflowTestSet.updated_at.desc())
        )
    ).scalars().all()
    return ok([_test_set_dict(ts) for ts in rows])


@router.post("/{workflow_id}/test-sets")
async def create_test_set(
    workflow_id: uuid.UUID,
    body: TestSetCreate,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wf = await _get_workflow(db, workflow_id, ctx)
    if not _can_edit(ctx, wf):
        raise AppError("无权在该工作流下创建测试集", code=403, status_code=403)
    ts = WorkflowTestSet(
        workflow_id=workflow_id,
        name=body.name,
        description=body.description,
        inputs_json=body.inputs_json or {},
        expected_keywords=_clean_keywords(body.expected_keywords),
        created_by=ctx.id,
    )
    db.add(ts)
    await db.commit()
    await db.refresh(ts)
    return ok(_test_set_dict(ts))


@router.put("/{workflow_id}/test-sets/{test_set_id}")
async def update_test_set(
    workflow_id: uuid.UUID,
    test_set_id: uuid.UUID,
    body: TestSetUpdate,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wf = await _get_workflow(db, workflow_id, ctx)
    if not _can_edit(ctx, wf):
        raise AppError("无权修改该测试集", code=403, status_code=403)
    ts = await _get_test_set(db, workflow_id, test_set_id)
    if body.name:
        ts.name = body.name
    if body.description is not None:
        ts.description = body.description
    if body.inputs_json is not None:
        ts.inputs_json = body.inputs_json
    if body.expected_keywords is not None:
        ts.expected_keywords = _clean_keywords(body.expected_keywords)
    await db.commit()
    await db.refresh(ts)
    return ok(_test_set_dict(ts))


@router.delete("/{workflow_id}/test-sets/{test_set_id}")
async def delete_test_set(
    workflow_id: uuid.UUID,
    test_set_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wf = await _get_workflow(db, workflow_id, ctx)
    if not _can_edit(ctx, wf):
        raise AppError("无权删除该测试集", code=403, status_code=403)
    ts = await _get_test_set(db, workflow_id, test_set_id)
    await db.delete(ts)
    await db.commit()
    return ok({"id": str(test_set_id)}, message="已删除")


def _sse(payload: dict) -> str:
    return f"event: {payload.get('type', 'message')}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
