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
from app.core.response import AppError, ok
from app.db.models import Workflow, WorkflowTestSet
from app.modules.agent_engine.engine import AgentRuntime, build_workflow_graph
from app.modules.agent_engine.router import _kb_ids_from_dsl
from app.modules.agent_engine.templates import empty_workflow_dsl
from app.modules.ai_gateway.service import decide_route
from app.modules.dms_kb.retrieval import get_kb_max_classification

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
