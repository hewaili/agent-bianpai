from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.adapters.llm.embeddings import embedding_provider_info
from app.adapters.llm.reranker import reranker_provider_info
from app.core.database import get_db
from app.core.deps import UserContext, require_roles
from app.core.response import ok
from app.db.models import AuditLog

router = APIRouter(prefix="/api/v1", tags=["M9 审计与运营"])


def _log_dict(log: AuditLog) -> dict:
    return {
        "id": log.id,
        "trace_id": log.trace_id,
        "user_id": str(log.user_id) if log.user_id else None,
        "subsidiary_id": str(log.subsidiary_id) if log.subsidiary_id else None,
        "dept_id": str(log.dept_id) if log.dept_id else None,
        "action_type": log.action_type,
        "target_id": log.target_id,
        "route_target": log.route_target,
        "masked_request": log.masked_request,
        "masked_response": log.masked_response,
        "prompt_tokens": log.prompt_tokens,
        "completion_tokens": log.completion_tokens,
        "latency_ms": log.latency_ms,
        "status": log.status,
        "created_at": log.created_at.isoformat(),
    }


@router.get("/audit/logs")
async def list_logs(
    action_type: str | None = None,
    route_target: str | None = None,
    limit: int = 50,
    offset: int = 0,
    ctx: UserContext = Depends(require_roles("platform_admin", "auditor")),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
    if action_type:
        stmt = stmt.where(AuditLog.action_type == action_type)
    if route_target:
        stmt = stmt.where(AuditLog.route_target == route_target)
    rows = (await db.execute(stmt.limit(min(limit, 200)).offset(offset))).scalars().all()
    total = (await db.execute(select(func.count()).select_from(AuditLog))).scalar_one()
    return ok({"total": total, "items": [_log_dict(x) for x in rows]})


@router.get("/audit/stats")
async def audit_stats(
    ctx: UserContext = Depends(require_roles("platform_admin", "auditor")),
    db: AsyncSession = Depends(get_db),
):
    actions = (
        await db.execute(select(AuditLog.action_type, func.count()).group_by(AuditLog.action_type))
    ).all()
    routes = (
        await db.execute(
            select(AuditLog.route_target, func.count()).group_by(AuditLog.route_target)
        )
    ).all()
    tokens = (
        await db.execute(
            select(
                func.coalesce(func.sum(AuditLog.prompt_tokens), 0),
                func.coalesce(func.sum(AuditLog.completion_tokens), 0),
            )
        )
    ).one()
    return ok(
        {
            "actions": [{"action_type": a, "count": c} for a, c in actions],
            "routes": [{"route_target": r or "unknown", "count": c} for r, c in routes],
            "prompt_tokens": tokens[0],
            "completion_tokens": tokens[1],
        }
    )


@router.get("/admin/gateway")
async def gateway_config(
    ctx: UserContext = Depends(require_roles("platform_admin")),
):
    return ok(
        {
            "airgap_mode": settings.airgap_mode,
            "mock_local_gpu_down": settings.mock_local_gpu_down,
            "local_model": settings.local_llm_model,
            "local_base_url": settings.local_llm_base_url or "（未配置，使用内置 Mock 本地推理）",
            "cloud_model": settings.cloud_llm_model,
            "cloud_base_url": settings.cloud_llm_base_url or "（未配置，使用 Mock 云端）",
            "rules": [
                "AIRGAP_MODE=true → 100% 强制本地模型，禁用外网",
                "挂载知识库最高密级 >= internal → 强制本地模型",
                "输入命中敏感词或图纸编号正则 → 强制本地模型",
                "本地推理不可用 → 返回 503 并写 blocked_fail_closed，绝不降级云端",
                "云端请求出域前统一执行 PII 脱敏（手机号/身份证/邮箱/客户编号）",
            ],
            "pii_fields": ["中国大陆手机号", "18 位身份证号", "邮箱", "客户编号", "银行卡号"],
            "embedding": embedding_provider_info(),
            "reranker": reranker_provider_info(),
        }
    )
