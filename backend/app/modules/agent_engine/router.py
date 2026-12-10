from __future__ import annotations

import json
import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.client import reset_counters
from app.core.audit import write_audit
from app.core.config import settings
from app.core.database import SessionLocal, get_db
from app.core.deps import UserContext, get_current_user
from app.core.response import AppError, ok
from app.modules.ai_gateway import billing_service as billing
from app.db.models import (
    Agent,
    AgentVersion,
    DigitalEmployee,
    KnowledgeBase,
    Tool,
    Workflow,
)
from app.modules.agent_engine.engine import (
    AgentRuntime,
    build_deep_agent_graph,
    build_workflow_graph,
)
from app.modules.agent_engine.templates import (
    autonomous_dsl,
    empty_workflow_dsl,
    workflow_dsl,
)
from app.modules.ai_gateway.service import ai_gateway, decide_route
from app.modules.dms_kb.retrieval import get_kb_max_classification
from app.modules.dms_kb.router import _visible_kbs

router = APIRouter(prefix="/api/v1/agents", tags=["M5 智能体编排"])

DEFAULT_DSL: dict[str, Any] = {
    "dsl_version": "3.0",
    "mode": "workflow",
    "variables": [],
    "nodes": [
        {"id": "start", "type": "start", "position": {"x": 80, "y": 200},
         "config": {"inputs": [{"name": "query", "type": "string", "required": True}]}},
        {"id": "kb_1", "type": "kb_retrieve", "position": {"x": 340, "y": 200},
         "config": {"kb_ids": [], "top_k": 5, "score_threshold": 0.55,
                    "strict_no_hallucination": True, "query_template": "{{start.query}}"}},
        {"id": "cond_1", "type": "condition", "position": {"x": 620, "y": 200},
         "config": {"branches": [
             {"branch_id": "valid", "expression": "kb_1.hit_status == 'valid'"},
             {"branch_id": "default", "expression": "default"},
         ]}},
        {"id": "llm_1", "type": "llm", "position": {"x": 900, "y": 120},
         "config": {"model_tier": "auto_route", "temperature": 0.2,
                    "system_prompt": "你是企业制度与工艺问答助手，仅依据检索片段作答，并标注来源文档与条款。",
                    "user_prompt": "问题：{{start.query}}\n检索片段：{{kb_1.chunks}}"}},
        {"id": "reply_hit", "type": "reply", "position": {"x": 1180, "y": 120},
         "config": {"content_template": "{{llm_1.text}}", "attach_citations_from": "kb_1"}},
        {"id": "reply_miss", "type": "reply", "position": {"x": 900, "y": 320},
         "config": {"content_template": "未在您有权查阅的有效知识库中找到相关条款，已自动登记至知识缺口清单并通知归口部门补充。",
                    "record_knowledge_gap": True}},
        {"id": "end", "type": "end", "position": {"x": 1460, "y": 200}, "config": {}},
    ],
    "edges": [
        {"source": "start", "target": "kb_1"},
        {"source": "kb_1", "target": "cond_1"},
        {"source": "cond_1", "sourceHandle": "valid", "target": "llm_1"},
        {"source": "cond_1", "sourceHandle": "default", "target": "reply_miss"},
        {"source": "llm_1", "target": "reply_hit"},
        {"source": "reply_hit", "target": "end"},
        {"source": "reply_miss", "target": "end"},
    ],
}


class AgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    mode: str = "workflow"
    agent_mode: str = "autonomous"
    icon: str = "bot"
    system_prompt: str | None = None
    model_id: str = "auto_route"
    kb_ids: list[str] = Field(default_factory=list)
    opening_statement: str | None = None
    bound_workflow_id: str | None = None
    dsl: dict | None = None
    tool_ids: list[str] = Field(default_factory=list)
    suggested_questions: list[str] = Field(default_factory=list)


class AgentUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    agent_mode: str | None = None
    icon: str | None = None
    system_prompt: str | None = None
    model_id: str | None = None
    kb_ids: list[str] | None = None
    opening_statement: str | None = None
    bound_workflow_id: str | None = None
    dsl: dict | None = None


class AiDraftRequest(BaseModel):
    requirement: str | None = Field(default=None, max_length=2000)
    description: str | None = Field(default=None, max_length=2000)


class AgentDraftSchema(BaseModel):
    """AI 创建智能体的结构化草稿（Pydantic 校验 + 白名单二次过滤）。"""

    name: str = ""
    description: str = ""
    system_prompt: str = ""
    opening_statement: str = ""
    suggested_questions: list[str] = Field(default_factory=list)
    recommended_kb_ids: list[str] = Field(default_factory=list)
    recommended_tool_ids: list[str] = Field(default_factory=list)
    icon: str = "bot"


class ChatRequest(BaseModel):
    query: str = Field(min_length=1)
    inputs: dict[str, Any] = Field(default_factory=dict)
    dsl: dict | None = None


def _agent_dict(agent: Agent, version: AgentVersion | None) -> dict:
    return {
        "id": str(agent.id),
        "name": agent.name,
        "description": agent.description,
        "mode": agent.mode,
        "agent_mode": agent.agent_mode or "autonomous",
        "icon": agent.icon or "bot",
        "system_prompt": agent.system_prompt,
        "model_id": agent.model_id or "auto_route",
        "kb_ids": agent.kb_ids or [],
        "opening_statement": agent.opening_statement,
        "bound_workflow_id": str(agent.bound_workflow_id) if agent.bound_workflow_id else None,
        "status": agent.status,
        "owner_id": str(agent.owner_id),
        "subsidiary_id": str(agent.subsidiary_id) if agent.subsidiary_id else None,
        "dept_id": str(agent.dept_id) if agent.dept_id else None,
        "current_version_id": str(agent.current_version_id) if agent.current_version_id else None,
        "version": version.version_no if version else 0,
        "dsl": version.dsl_json if version else None,
        "created_at": agent.created_at.isoformat(),
        "updated_at": agent.updated_at.isoformat() if agent.updated_at else None,
    }


async def _load_bound_workflow(
    db: AsyncSession, raw_id: str | None, ctx: UserContext
) -> Workflow | None:
    if not raw_id:
        return None
    try:
        wid = uuid.UUID(str(raw_id))
    except ValueError as exc:
        raise AppError("绑定工作流 ID 非法", code=400, status_code=400) from exc
    wf = await db.get(Workflow, wid)
    if not wf:
        raise AppError("绑定的工作流不存在", code=404, status_code=404)
    allowed = (
        wf.owner_id == ctx.id
        or ctx.role == "platform_admin"
        or (wf.status == "published" and (wf.dept_id is None or wf.dept_id == ctx.dept_id))
    )
    if not allowed:
        raise AppError("无权使用该工作流（草稿仅创建人可绑定）", code=403, status_code=403)
    return wf


async def _latest_version(db: AsyncSession, agent_id: uuid.UUID) -> AgentVersion | None:
    return (
        await db.execute(
            select(AgentVersion)
            .where(AgentVersion.agent_id == agent_id)
            .order_by(AgentVersion.version_no.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _current_version(db: AsyncSession, agent: Agent) -> AgentVersion | None:
    if agent.current_version_id:
        v = await db.get(AgentVersion, agent.current_version_id)
        if v:
            return v
    return await _latest_version(db, agent.id)


def _kb_ids_from_dsl(dsl: dict) -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []
    for node in dsl.get("nodes", []):
        if node.get("type") == "kb_retrieve":
            for k in node.get("config", {}).get("kb_ids", []) or []:
                try:
                    ids.append(uuid.UUID(str(k)))
                except ValueError:
                    continue
    for k in dsl.get("allowed_kb_ids", []) or []:
        try:
            ids.append(uuid.UUID(str(k)))
        except ValueError:
            continue
    return ids


def _has_code(dsl: dict) -> bool:
    return any(n.get("type") == "code_python" for n in dsl.get("nodes", []))


def _can_edit(ctx: UserContext, agent: Agent) -> bool:
    """工作室写权限：仅创建人本人；platform_admin 可做离职代管/下线等管理操作。"""
    return agent.owner_id == ctx.id or ctx.role == "platform_admin"


def _can_view(ctx: UserContext, agent: Agent) -> bool:
    """草稿仅创建人/平台管理员可见；已发布智能体可供员工端访问。"""
    if agent.owner_id == ctx.id or ctx.role == "platform_admin":
        return True
    return agent.status == "published"


@router.get("")
async def list_agents(
    scope: str = "mine",
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """scope=mine（默认，工作室仅本人）/ published（员工工作台）/ all（仅平台管理员）。"""
    stmt = select(Agent)
    if scope == "all":
        if ctx.role != "platform_admin":
            raise AppError("仅平台管理员可查看全部智能体", code=403, status_code=403)
    elif scope == "published":
        access = [Agent.owner_id == ctx.id]
        if ctx.dept_id:
            access.append(Agent.dept_id == ctx.dept_id)
        if ctx.subsidiary_id:
            access.append(Agent.subsidiary_id == ctx.subsidiary_id)
        if ctx.is_hq_global_admin:
            access.append(Agent.id.isnot(None))
        stmt = stmt.where(Agent.status == "published", or_(*access))
    else:
        stmt = stmt.where(Agent.owner_id == ctx.id)
    agents = (await db.execute(stmt.order_by(Agent.created_at.desc()))).scalars().all()
    data = []
    for a in agents:
        data.append(_agent_dict(a, await _current_version(db, a)))
    return ok(data)


@router.post("")
async def create_agent(
    body: AgentCreate,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if ctx.role not in ("platform_admin", "developer", "dept_admin"):
        raise AppError("仅开发者或管理员可创建智能体", code=403, status_code=403)
    if body.agent_mode not in ("autonomous", "chatflow"):
        raise AppError("agent_mode 仅支持 autonomous / chatflow", code=400, status_code=400)

    wf = await _load_bound_workflow(db, body.bound_workflow_id, ctx)
    if wf is not None:
        agent_mode, engine_mode = "chatflow", "workflow"
        dsl = body.dsl or wf.dsl_json
    elif body.dsl is not None:
        dsl = body.dsl
        agent_mode = body.agent_mode
        engine_mode = "deep_agent" if dsl.get("mode") == "deep_agent" else "workflow"
    elif body.agent_mode == "chatflow":
        agent_mode, engine_mode = "chatflow", "workflow"
        dsl = empty_workflow_dsl(body.name)
    else:
        agent_mode, engine_mode = "autonomous", "deep_agent"
        dsl = autonomous_dsl(body.system_prompt, body.kb_ids)

    # AI 草稿携带的推荐工具与推荐问题写入 DSL，供编排页预览与后续编辑复用
    if body.tool_ids:
        dsl["allowed_tool_ids"] = list(body.tool_ids)
    if body.suggested_questions:
        dsl["suggested_questions"] = list(body.suggested_questions)[:3]

    agent = Agent(
        name=body.name,
        description=body.description,
        mode=engine_mode,
        agent_mode=agent_mode,
        icon=body.icon or "bot",
        system_prompt=body.system_prompt,
        model_id=body.model_id or "auto_route",
        kb_ids=list(body.kb_ids or []),
        opening_statement=body.opening_statement,
        bound_workflow_id=wf.id if wf else None,
        subsidiary_id=ctx.subsidiary_id,
        dept_id=ctx.dept_id,
        owner_id=ctx.id,
    )
    db.add(agent)
    await db.flush()
    version = AgentVersion(
        agent_id=agent.id,
        version_no=1,
        dsl_json=dsl,
        mounted_kb_ids=_kb_ids_from_dsl(dsl),
        has_custom_code=_has_code(dsl),
        max_classification="public",
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    await db.commit()
    await db.refresh(agent)
    return ok(_agent_dict(agent, version))


DRAFT_SYSTEM_PROMPT = (
    "你是企业智能体配置助手。根据用户的一句话需求，从给定候选知识库/工具中挑选最匹配项，"
    "只输出一个 JSON 对象（不要任何解释文字）：\n"
    '{"name":"不超过30字的名称","description":"不超过200字的简介",'
    '"system_prompt":"必须包含 # 角色 / # 核心职责 / # 约束 三段，约束需写明仅依据检索内容作答、无命中严格拒答并登记知识缺口",'
    '"opening_statement":"一句开场白",'
    '"suggested_questions":["推荐问题1","推荐问题2","推荐问题3"],'
    '"recommended_kb_ids":["只能从候选知识库 id 中选择"],'
    '"recommended_tool_ids":["只能从候选工具 id 中选择"],'
    '"icon":"bot|flow|book|spark|chat 之一"}'
)
DRAFT_ICONS = ("bot", "flow", "book", "spark", "chat")
_CLEARANCE_RANK = {"public": 0, "internal": 1, "confidential": 2}


def _dedup(seq: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for x in seq:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def _pick_related(requirement: str, items: list, text_fn, limit: int = 2) -> list:
    """按关键词重合度从候选集中挑选相关项；无命中时退化为取前 N 个。"""
    tokens = [t for t in re.split(r"[\s，,、。；;：:（）()【】\[\]/]+", requirement) if len(t) >= 2]
    scored: list[tuple[int, object]] = []
    for it in items:
        text = text_fn(it)
        score = sum(1 for t in tokens if t in text)
        scored.append((score, it))
    scored.sort(key=lambda x: x[0], reverse=True)
    picked = [it for s, it in scored if s > 0][:limit]
    if not picked:
        picked = [it for _, it in scored][:limit]
    return picked


def _structured_prompt(name: str, desc: str) -> str:
    return (
        f"# 角色\n你是「{name}」，服务集团内部员工的专业智能助手。\n\n"
        f"# 核心职责\n{desc or '依据授权知识库，准确解答用户问题并标注来源。'}\n\n"
        "# 约束\n仅依据检索内容作答；检索无命中或仅有废止资料时严格拒答，"
        "并提示已登记知识缺口；严禁编造或超出权限作答。"
    )


def _ensure_prompt_structure(prompt: str, name: str, desc: str) -> str:
    if all(h in prompt for h in ("# 角色", "# 核心职责", "# 约束")):
        return prompt
    base = _structured_prompt(name, desc)
    return base if not prompt else f"{base}\n\n{prompt}"


def _fallback_draft(requirement: str, kbs: list, tools: list) -> dict:
    brief = requirement.strip()
    name = (brief[:14] or "AI 智能助手").strip()
    desc = brief[:120]
    kb_ids = [
        str(k.id)
        for k in _pick_related(brief, kbs, lambda k: f"{k.name} {k.description or ''}", 2)
    ]
    tool_ids = [
        str(t.id)
        for t in _pick_related(
            brief, tools, lambda t: f"{t.name} {t.domain} {t.data_scope_desc or ''}", 2
        )
    ]
    return {
        "name": name,
        "description": desc,
        "system_prompt": _structured_prompt(name, desc),
        "opening_statement": f"你好，我是{name}，请描述你的问题或任务。",
        "suggested_questions": [
            f"{name}能帮我做什么？",
            "请给出依据与出处",
            "没有相关资料时你会怎么处理？",
        ],
        "recommended_kb_ids": kb_ids,
        "recommended_tool_ids": tool_ids,
        "icon": "bot",
    }


def _extract_json(text: str) -> dict | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _sanitize_draft(
    data: dict, fallback: dict, kb_ids: list[str], tool_ids: list[str]
) -> dict:
    raw_sq = data.get("suggested_questions") or []
    sq = [str(q).strip() for q in raw_sq if str(q).strip()][:3]
    if len(sq) < 3:
        extra = [q for q in fallback["suggested_questions"] if q not in sq]
        sq = (sq + extra)[:3]
    result = {
        "name": (str(data.get("name") or fallback["name"]).strip()[:30]) or fallback["name"],
        "description": str(data.get("description") or fallback["description"]).strip()[:200],
        "system_prompt": str(data.get("system_prompt") or fallback["system_prompt"]).strip()[:2000],
        "opening_statement": str(
            data.get("opening_statement") or fallback["opening_statement"]
        ).strip()[:300],
        "suggested_questions": sq,
        "recommended_kb_ids": kb_ids,
        "recommended_tool_ids": tool_ids,
        "icon": data.get("icon") if data.get("icon") in DRAFT_ICONS else "bot",
    }
    result["system_prompt"] = _ensure_prompt_structure(
        result["system_prompt"], result["name"], result["description"]
    )
    # Pydantic 校验（字段类型/默认值），确保返回结构稳定
    return AgentDraftSchema.model_validate(result).model_dump()


async def _ai_draft(requirement: str, ctx: UserContext, db: AsyncSession) -> dict:
    # 红线：候选集仅取当前用户有权访问的知识库/工具，且只暴露 id/name/description/classification
    kbs = await _visible_kbs(db, ctx)
    tools = (await db.execute(select(Tool).order_by(Tool.created_at))).scalars().all()

    fallback = _fallback_draft(requirement, kbs, tools)
    mock_json = json.dumps(fallback, ensure_ascii=False)

    kb_payload = [
        {
            "id": str(k.id),
            "name": k.name,
            "description": (k.description or "")[:80],
            "classification": k.classification,
        }
        for k in kbs
    ]
    tool_payload = [
        {"id": str(t.id), "name": t.name, "description": (t.data_scope_desc or "")[:80]}
        for t in tools
    ]
    user_prompt = (
        "用户需求：\n"
        + requirement
        + "\n\n候选知识库（只能从中选择 id）：\n"
        + json.dumps(kb_payload, ensure_ascii=False)
        + "\n\n候选工具（只能从中选择 id）：\n"
        + json.dumps(tool_payload, ensure_ascii=False)
    )

    kb_max = "public"
    for k in kbs:
        if _CLEARANCE_RANK.get(k.classification, 1) > _CLEARANCE_RANK.get(kb_max, 0):
            kb_max = k.classification

    res = await ai_gateway.draft(
        db,
        ctx,
        requirement=requirement,
        messages=[
            {"role": "system", "content": DRAFT_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        schema=AgentDraftSchema,
        mock_json=mock_json,
        kb_max_classification=kb_max,
    )

    parsed = res.get("data") if isinstance(res.get("data"), dict) else None
    if parsed is None and res.get("text"):
        parsed = _extract_json(str(res.get("text") or ""))
    source = "llm" if parsed is not None and not res.get("error") else "template"
    if parsed is None:
        parsed = fallback

    # 强白名单二次校验：剔除模型幻觉/越权推荐
    kb_id_set = {str(k.id) for k in kbs}
    tool_id_set = {str(t.id) for t in tools}
    kb_ids = _dedup(
        [str(x) for x in (parsed.get("recommended_kb_ids") or []) if str(x) in kb_id_set]
    )[:5]
    tool_ids = _dedup(
        [str(x) for x in (parsed.get("recommended_tool_ids") or []) if str(x) in tool_id_set]
    )[:5]

    draft = _sanitize_draft(parsed, fallback, kb_ids, tool_ids)
    draft.update(
        {
            "source": source,
            "route": res.get("route"),
            "route_reason": res.get("reason"),
        }
    )
    return draft


@router.post("/ai-draft")
async def ai_draft(
    body: AiDraftRequest,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    requirement = (body.requirement or body.description or "").strip()
    if len(requirement) < 2:
        raise AppError("请用一句话描述你想要的智能体", code=400, status_code=400)
    return ok(await _ai_draft(requirement, ctx, db))


@router.get("/templates/default")
async def default_template(ctx: UserContext = Depends(get_current_user)):
    return ok({"workflow": DEFAULT_DSL})


@router.get("/{agent_id}")
async def get_agent(
    agent_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise AppError("智能体不存在", code=404, status_code=404)
    if not _can_view(ctx, agent):
        raise AppError("无权查看该智能体（草稿仅创建人可见）", code=403, status_code=403)
    return ok(_agent_dict(agent, await _current_version(db, agent)))


@router.put("/{agent_id}")
async def update_agent(
    agent_id: uuid.UUID,
    body: AgentUpdate,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise AppError("智能体不存在", code=404, status_code=404)
    if not _can_view(ctx, agent):
        raise AppError("无权查看该智能体（草稿仅创建人可见）", code=403, status_code=403)
    if not _can_edit(ctx, agent):
        raise AppError("无权修改该智能体", code=403, status_code=403)

    if body.name:
        agent.name = body.name
    if body.description is not None:
        agent.description = body.description
    if body.icon is not None:
        agent.icon = body.icon
    if body.system_prompt is not None:
        agent.system_prompt = body.system_prompt
    if body.model_id is not None:
        agent.model_id = body.model_id
    if body.kb_ids is not None:
        agent.kb_ids = list(body.kb_ids)
    if body.opening_statement is not None:
        agent.opening_statement = body.opening_statement

    new_dsl = body.dsl
    rebuild = False
    if body.bound_workflow_id is not None:
        if body.bound_workflow_id == "":
            agent.bound_workflow_id = None
            agent.agent_mode = "autonomous"
            rebuild = True
        else:
            wf = await _load_bound_workflow(db, body.bound_workflow_id, ctx)
            agent.bound_workflow_id = wf.id if wf else None
            agent.agent_mode = "chatflow"
            if new_dsl is None and wf is not None:
                new_dsl = wf.dsl_json
    if body.agent_mode is not None and body.bound_workflow_id is None:
        agent.agent_mode = body.agent_mode
        rebuild = True
    if body.system_prompt is not None or body.kb_ids is not None or body.model_id is not None:
        rebuild = True

    if new_dsl is None:
        if agent.bound_workflow_id:
            wf = await db.get(Workflow, agent.bound_workflow_id)
            new_dsl = wf.dsl_json if wf else None
        elif agent.agent_mode == "autonomous" and rebuild:
            new_dsl = autonomous_dsl(agent.system_prompt, [str(k) for k in agent.kb_ids or []])
            # 保留 AI 草稿写入的推荐问题与工具绑定，避免编辑时被重建覆盖
            prev = await _latest_version(db, agent.id)
            if prev and isinstance(prev.dsl_json, dict):
                for key in ("suggested_questions", "allowed_tool_ids"):
                    if prev.dsl_json.get(key):
                        new_dsl[key] = prev.dsl_json[key]

    version = await _latest_version(db, agent.id)
    if new_dsl is not None:
        agent.mode = "deep_agent" if new_dsl.get("mode") == "deep_agent" else "workflow"
        if version and agent.status != "published":
            version.dsl_json = new_dsl
            version.mounted_kb_ids = _kb_ids_from_dsl(new_dsl)
            version.has_custom_code = _has_code(new_dsl)
            version.max_classification = await get_kb_max_classification(
                db, _kb_ids_from_dsl(new_dsl)
            )
        else:
            next_no = (version.version_no + 1) if version else 1
            new_version = AgentVersion(
                agent_id=agent.id,
                version_no=next_no,
                dsl_json=new_dsl,
                mounted_kb_ids=_kb_ids_from_dsl(new_dsl),
                has_custom_code=_has_code(new_dsl),
                max_classification=await get_kb_max_classification(db, _kb_ids_from_dsl(new_dsl)),
            )
            db.add(new_version)
            await db.flush()
            version = new_version
            if agent.status != "published":
                agent.current_version_id = version.id
    await db.commit()
    return ok(_agent_dict(agent, version))


@router.delete("/{agent_id}")
async def delete_agent(
    agent_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """删除草稿智能体（已发布需先下架；被数字员工引用时禁止删除）。"""
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise AppError("智能体不存在", code=404, status_code=404)
    if not _can_edit(ctx, agent):
        raise AppError("无权删除该智能体", code=403, status_code=403)
    if agent.status == "published":
        raise AppError("已发布的智能体不可直接删除，请先下架为草稿", code=400, status_code=400)
    ref = await db.execute(
        select(DigitalEmployee.id).where(DigitalEmployee.agent_id == agent.id).limit(1)
    )
    if ref.scalar_one_or_none():
        raise AppError("该智能体已被数字员工岗位引用，无法删除", code=409, status_code=409)
    # agents.current_version_id 与 agent_versions 形成循环引用，先解除再删
    agent.current_version_id = None
    await db.flush()
    await db.delete(agent)
    await db.commit()
    return ok({"deleted": str(agent_id)})


@router.post("/{agent_id}/publish")
async def publish_agent(
    agent_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise AppError("智能体不存在", code=404, status_code=404)
    if not _can_view(ctx, agent):
        raise AppError("无权查看该智能体（草稿仅创建人可见）", code=403, status_code=403)
    if not _can_edit(ctx, agent):
        raise AppError("无权发布该智能体", code=403, status_code=403)
    version = await _latest_version(db, agent.id)
    if not version:
        raise AppError("尚未保存任何版本", code=400, status_code=400)
    agent.status = "published"
    agent.current_version_id = version.id
    version.published_by = ctx.id
    await db.commit()
    return ok(_agent_dict(agent, version), message="已发布")


@router.get("/{agent_id}/versions")
async def list_agent_versions(
    agent_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """版本列表（含各版本元数据，供对比与回滚选择）。"""
    agent = await db.get(Agent, agent_id)
    if not agent or not _can_view(ctx, agent):
        raise AppError("智能体不存在或无权查看", code=404, status_code=404)
    versions = (
        await db.execute(
            select(AgentVersion)
            .where(AgentVersion.agent_id == agent_id)
            .order_by(AgentVersion.version_no.desc())
        )
    ).scalars().all()
    return ok(
        [
            {
                "id": str(v.id),
                "version_no": v.version_no,
                "mounted_kb_count": len(v.mounted_kb_ids or []),
                "mounted_tool_count": len(v.mounted_tool_ids or []),
                "has_custom_code": v.has_custom_code,
                "max_classification": v.max_classification,
                "published_by": str(v.published_by) if v.published_by else None,
                "created_at": v.created_at.isoformat() if v.created_at else None,
                "is_current": agent.current_version_id == v.id,
            }
            for v in versions
        ]
    )


@router.get("/{agent_id}/versions/{version_no}")
async def get_agent_version(
    agent_id: uuid.UUID,
    version_no: int,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """单版本完整 DSL 快照（供版本对比）。"""
    agent = await db.get(Agent, agent_id)
    if not agent or not _can_view(ctx, agent):
        raise AppError("智能体不存在或无权查看", code=404, status_code=404)
    v = (
        await db.execute(
            select(AgentVersion).where(
                AgentVersion.agent_id == agent_id, AgentVersion.version_no == version_no
            )
        )
    ).scalar_one_or_none()
    if not v:
        raise AppError("版本不存在", code=404, status_code=404)
    return ok(
        {
            "id": str(v.id),
            "version_no": v.version_no,
            "dsl": v.dsl_json,
            "mounted_kb_ids": [str(x) for x in (v.mounted_kb_ids or [])],
            "mounted_tool_ids": [str(x) for x in (v.mounted_tool_ids or [])],
            "has_custom_code": v.has_custom_code,
            "max_classification": v.max_classification,
            "created_at": v.created_at.isoformat() if v.created_at else None,
        }
    )


@router.post("/{agent_id}/versions/{version_no}/rollback")
async def rollback_agent_version(
    agent_id: uuid.UUID,
    version_no: int,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """回滚：将智能体当前生效配置切换到指定历史版本快照。"""
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise AppError("智能体不存在", code=404, status_code=404)
    if not _can_edit(ctx, agent):
        raise AppError("无权回滚该智能体", code=403, status_code=403)
    v = (
        await db.execute(
            select(AgentVersion).where(
                AgentVersion.agent_id == agent_id, AgentVersion.version_no == version_no
            )
        )
    ).scalar_one_or_none()
    if not v:
        raise AppError("版本不存在", code=404, status_code=404)
    if agent.current_version_id == v.id:
        raise AppError("该版本已是当前生效版本", code=400, status_code=400)
    from_version = await _current_version(db, agent)
    agent.current_version_id = v.id
    await write_audit(
        db,
        action_type="agent_version_rollback",
        user=ctx,
        target_id=str(agent.id),
        request={"to_version": version_no, "from_version": from_version.version_no if from_version else None},
        response={"rolled_back": True},
    )
    await db.commit()
    return ok(
        {"agent_id": str(agent.id), "rolled_back_to": version_no},
        message=f"已回滚到版本 v{version_no}",
    )


@router.post("/{agent_id}/chat/stream")
async def chat_stream(
    agent_id: uuid.UUID,
    body: ChatRequest,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    agent = await db.get(Agent, agent_id)
    if not agent:
        raise AppError("智能体不存在", code=404, status_code=404)
    if not _can_view(ctx, agent):
        raise AppError("无权访问该智能体（草稿仅创建人可见）", code=403, status_code=403)

    dsl = body.dsl
    if dsl is None:
        version = await _current_version(db, agent)
        if not version:
            raise AppError("智能体尚未配置编排", code=400, status_code=400)
        dsl = version.dsl_json

    kb_ids = _kb_ids_from_dsl(dsl)
    # 仅当存在「未挂载知识库」的检索节点时，智能体级知识库才会在运行期回退生效，
    # 此时必须把它们纳入密级评估，避免公开库路由掩盖机密内容。
    has_unmounted = any(
        n.get("type") == "kb_retrieve" and not (n.get("config", {}).get("kb_ids") or [])
        for n in dsl.get("nodes", [])
    )
    if has_unmounted:
        for raw in agent.kb_ids or []:
            try:
                kid = uuid.UUID(str(raw))
            except ValueError:
                continue
            if kid not in kb_ids:
                kb_ids.append(kid)
    kb_max = await get_kb_max_classification(db, kb_ids)

    # 预算硬拦截预检（生成器启动前拦截，保证返回 HTTP 429 而非 SSE error 事件）
    await billing.precheck_budget(db, ctx, target_id=str(agent.id))

    # Fail-Closed 预检：本地不可用时直接 503，绝不进入云端降级分支
    requested_model = agent.model_id or "auto_route"
    if settings.mock_local_gpu_down and decide_route(body.query, kb_max, requested_model) == "local_vllm":
        async with SessionLocal() as audit_db:
            await write_audit(
                audit_db,
                action_type="llm_call",
                status="error",
                user=ctx,
                request={"query": body.query},
                response={"error": "local_gpu_down"},
                route_target="blocked_fail_closed",
                target_id=str(agent.id),
            )
            await audit_db.commit()
        raise AppError(
            "本地推理节点不可用，出于安全策略已阻断本次请求（禁止降级云端）",
            code=503,
            status_code=503,
        )

    runtime = AgentRuntime(
        ctx,
        kb_max,
        default_model_id=requested_model,
        default_kb_ids=[str(k) for k in (agent.kb_ids or [])],
    )
    target_id = str(agent.id)

    async def event_stream():
        reset_counters()
        yield _sse(
            {
                "type": "start",
                "agent_id": target_id,
                "kb_max_classification": kb_max,
                "requested_model": requested_model,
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
            if dsl.get("mode") == "deep_agent":
                graph = build_deep_agent_graph(dsl, runtime)
            else:
                graph = build_workflow_graph(dsl, runtime)
            initial = {
                "query": body.query,
                "inputs": {**body.inputs, "__sys__": {
                    "user_name": ctx.name,
                    "employee_no": ctx.employee_no,
                    "subsidiary_id": str(ctx.subsidiary_id) if ctx.subsidiary_id else "",
                    "dept_id": str(ctx.dept_id) if ctx.dept_id else "",
                    "clearance_level": ctx.clearance_level,
                }},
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
                        if isinstance(update, dict):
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
            yield _sse({"type": "done", "reply": "", "citations": [], "route": "blocked_fail_closed"})
        except Exception as exc:  # noqa: BLE001
            yield _sse({"type": "error", "message": f"编排执行异常：{exc}", "code": 500})
            yield _sse({"type": "done", "reply": "", "citations": [], "route": None})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse(payload: dict) -> str:
    return f"event: {payload.get('type', 'message')}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
