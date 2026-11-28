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
from app.db.models import Tool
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
