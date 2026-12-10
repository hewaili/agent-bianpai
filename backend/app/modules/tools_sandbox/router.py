from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import Timer, write_audit
from app.core.database import get_db
from app.core.deps import UserContext, get_current_user, require_roles
from app.core.response import AppError, ok
from app.core.security import encrypt_secret
from app.db.models import AuditLog, Tool
from app.modules.tools_sandbox.executor import pick_mock_endpoint, tool_executor

router = APIRouter(prefix="/api/v1/tools", tags=["M4 工具链与沙箱"])


class ToolCreate(BaseModel):
    name: str
    domain: str = "general"
    protocol: str = "python_func"
    data_scope_desc: str = ""
    requires_internet: bool = False
    credentials: str | None = None
    endpoint_url: str | None = None
    schema_def: dict = {}


class ToolTest(BaseModel):
    params: dict = {}


def _tool_dict(t: Tool) -> dict:
    return {
        "id": str(t.id),
        "name": t.name,
        "domain": t.domain,
        "protocol": t.protocol,
        "schema_def": t.schema_def,
        "endpoint_url": t.endpoint_url,
        "requires_internet": t.requires_internet,
        "data_scope_desc": t.data_scope_desc,
        "credential_status": "已托管（AES-256-GCM）" if t.encrypted_credentials else "未配置",
        "qps_limit": t.qps_limit,
        "daily_quota": t.daily_quota,
    }


@router.get("/stats")
async def tool_health_stats(
    ctx: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """L-08b 工具健康巡检：按工具聚合调用量 / 成功率 / 平均耗时 / 近 7 日趋势。"""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import func

    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    rows = (
        await db.execute(
            select(
                AuditLog.target_id.label("tool_id"),
                AuditLog.status,
                func.count().label("cnt"),
                func.avg(AuditLog.latency_ms).label("avg_ms"),
            )
            .where(AuditLog.action_type == "tool_call", AuditLog.created_at >= week_ago)
            .group_by(AuditLog.target_id, AuditLog.status)
        )
    ).all()
    daily = (
        await db.execute(
            select(
                AuditLog.target_id.label("tool_id"),
                func.date(AuditLog.created_at).label("day"),
                AuditLog.status,
                func.count().label("cnt"),
            )
            .where(AuditLog.action_type == "tool_call", AuditLog.created_at >= week_ago)
            .group_by(AuditLog.target_id, func.date(AuditLog.created_at), AuditLog.status)
        )
    ).all()
    tools = {str(t.id): t for t in (await db.execute(select(Tool))).scalars()}
    agg: dict[str, dict] = {
        tid: {"tool_id": tid, "tool_name": t.name, "total": 0, "failed": 0, "avg_latency_ms": 0, "trend": {}}
        for tid, t in tools.items()
    }
    for r in rows:
        entry = agg.get(str(r.tool_id))
        if not entry:
            continue
        entry["total"] += r.cnt
        if r.status != "ok":
            entry["failed"] += r.cnt
        if r.avg_ms is not None:
            entry["avg_latency_ms"] = round(
                (entry["avg_latency_ms"] * (entry["total"] - r.cnt) + float(r.avg_ms) * r.cnt) / entry["total"], 1
            )
    for r in daily:
        entry = agg.get(str(r.tool_id))
        if not entry:
            continue
        day = entry["trend"].setdefault(r.day, {"ok": 0, "error": 0})
        day["error" if r.status != "ok" else "ok"] += r.cnt
    for entry in agg.values():
        entry["success_rate"] = round((entry["total"] - entry["failed"]) / entry["total"] * 100, 1) if entry["total"] else None
        entry["trend"] = dict(sorted(entry["trend"].items()))
    return ok(sorted(agg.values(), key=lambda x: -(x["total"])))


@router.get("")
async def list_tools(
    ctx: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    tools = (await db.execute(select(Tool).order_by(Tool.created_at))).scalars().all()
    return ok([_tool_dict(t) for t in tools])


@router.post("")
async def create_tool(
    body: ToolCreate,
    ctx: UserContext = Depends(require_roles("platform_admin", "developer")),
    db: AsyncSession = Depends(get_db),
):
    tool = Tool(
        name=body.name,
        domain=body.domain,
        protocol=body.protocol,
        schema_def=body.schema_def,
        endpoint_url=body.endpoint_url or pick_mock_endpoint(body.name),
        requires_internet=body.requires_internet,
        data_scope_desc=body.data_scope_desc or "按请求人实时权限过滤",
        encrypted_credentials=encrypt_secret(body.credentials) if body.credentials else None,
        owner_id=ctx.id,
    )
    db.add(tool)
    await db.commit()
    return ok(_tool_dict(tool))


@router.get("/{tool_id}")
async def get_tool(
    tool_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    tool = await db.get(Tool, tool_id)
    if not tool:
        raise AppError("工具不存在", code=404, status_code=404)
    return ok(_tool_dict(tool))


@router.post("/{tool_id}/test")
async def test_tool(
    tool_id: uuid.UUID,
    body: ToolTest,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    tool = await db.get(Tool, tool_id)
    if not tool:
        raise AppError("工具不存在", code=404, status_code=404)
    timer = Timer()
    try:
        result = await tool_executor.execute(db, tool, ctx, body.params)
    except AppError as exc:
        await write_audit(
            db,
            action_type="tool_call",
            status="error",
            user=ctx,
            target_id=str(tool.id),
            request=body.params,
            response={"error": exc.message},
            latency_ms=timer.ms,
        )
        await db.commit()
        raise
    await write_audit(
        db,
        action_type="tool_call",
        user=ctx,
        target_id=str(tool.id),
        request=body.params,
        response={"row_count": result["row_count"], "scope": tool.data_scope_desc},
        latency_ms=timer.ms,
    )
    await db.commit()
    return ok(result)
