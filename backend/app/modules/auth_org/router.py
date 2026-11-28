from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import UserContext, get_current_user, require_roles
from app.core.response import AppError, ok
from app.core.security import create_access_token, verify_password
from app.db.models import (
    Agent,
    AuditLog,
    Document,
    DocumentChunk,
    KnowledgeGap,
    MarketplaceItem,
    Organization,
    User,
)

router = APIRouter(prefix="/api/v1", tags=["M1 组织与认证"])

VIEW_BY_ROLE = {
    "user": ["portal"],
    "developer": ["portal", "studio"],
    "dept_admin": ["portal", "studio", "admin"],
    "platform_admin": ["portal", "studio", "admin"],
    "auditor": ["portal", "audit"],
    "de_owner": ["portal", "studio"],
}

SEED_ACCOUNTS = [
    {"username": "admin_hq", "password": "Admin@123", "name": "张总", "role": "platform_admin", "label": "总部全局管理员"},
    {"username": "dev_suba", "password": "Dev@123", "name": "李工", "role": "developer", "label": "子公司A 机密研发开发者"},
    {"username": "fin_subb", "password": "Fin@123", "name": "王财务", "role": "user", "label": "子公司B 内部财务员工"},
    {"username": "auditor_hq", "password": "Audit@123", "name": "赵审计", "role": "auditor", "label": "集团审计员（只读）"},
    {"username": "legal_hq", "password": "Legal@123", "name": "陈法务", "role": "dept_admin", "label": "总部法务部门管理员"},
]


class LoginBody(BaseModel):
    username: str
    password: str
    mock_role: str | None = None


def _user_payload(user: User) -> dict:
    return {
        "id": str(user.id),
        "username": user.username,
        "name": user.name,
        "employee_no": user.employee_no,
        "role": user.role,
        "subsidiary_id": str(user.subsidiary_id) if user.subsidiary_id else None,
        "dept_id": str(user.dept_id) if user.dept_id else None,
        "clearance_level": user.clearance_level,
        "is_hq_global_admin": user.is_hq_global_admin,
        "views": VIEW_BY_ROLE.get(user.role, ["portal"]),
    }


async def _issue_token(db: AsyncSession, user: User) -> dict:
    token = create_access_token(user_id=str(user.id), token_version=user.token_version, role=user.role)
    org = await db.get(Organization, user.subsidiary_id) if user.subsidiary_id else None
    dept = await db.get(Organization, user.dept_id) if user.dept_id else None
    data = _user_payload(user)
    data["subsidiary_name"] = org.name if org else "集团总部"
    data["dept_name"] = dept.name if dept else "—"
    return {"token": token, "token_type": "bearer", "user": data}


@router.post("/auth/login")
async def login(body: LoginBody, db: AsyncSession = Depends(get_db)):
    user = (
        await db.execute(select(User).where(User.username == body.username))
    ).scalar_one_or_none()
    if not user or not verify_password(body.password, user.password_hash):
        raise AppError("账号或密码错误", code=401, status_code=401)
    if not user.is_active:
        raise AppError("账号已停用，请联系管理员", code=401, status_code=401)
    return ok(await _issue_token(db, user))


def _demo_switch_allowed() -> bool:
    return bool(settings.use_mock_adapters or settings.demo_switch_enabled)


@router.get("/auth/capabilities")
async def auth_capabilities():
    return ok(
        {
            "identity_provider": settings.identity_provider,
            "mock_adapters": settings.use_mock_adapters,
            "demo_switch_enabled": _demo_switch_allowed(),
            "airgap_mode": settings.airgap_mode,
        }
    )


@router.post("/auth/switch-mock")
async def switch_mock(body: LoginBody, db: AsyncSession = Depends(get_db)):
    """演示角色免密切换：USE_MOCK_ADAPTERS=true 或 DEMO_SWITCH_ENABLED=true 时开放。"""
    if not _demo_switch_allowed():
        raise AppError(
            "当前环境未开启演示角色切换（需 USE_MOCK_ADAPTERS 或 DEMO_SWITCH_ENABLED）",
            code=403,
            status_code=403,
        )
    user = (
        await db.execute(select(User).where(User.username == body.username))
    ).scalar_one_or_none()
    if not user or not user.is_active:
        raise AppError("种子账号不可用", code=404, status_code=404)
    return ok(await _issue_token(db, user))


@router.get("/auth/seed-accounts")
async def seed_accounts():
    if not _demo_switch_allowed():
        return ok([])
    return ok(SEED_ACCOUNTS)


@router.get("/auth/me")
async def me(ctx: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    user = await db.get(User, ctx.id)
    data = _user_payload(user)
    org = await db.get(Organization, user.subsidiary_id) if user.subsidiary_id else None
    dept = await db.get(Organization, user.dept_id) if user.dept_id else None
    data["subsidiary_name"] = org.name if org else "集团总部"
    data["dept_name"] = dept.name if dept else "—"
    return ok(data)


@router.get("/orgs")
async def list_orgs(
    ctx: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    rows = (await db.execute(select(Organization).order_by(Organization.created_at))).scalars().all()
    return ok(
        [
            {
                "id": str(o.id),
                "name": o.name,
                "org_type": o.org_type,
                "parent_id": str(o.parent_id) if o.parent_id else None,
                "subsidiary_id": str(o.subsidiary_id) if o.subsidiary_id else None,
            }
            for o in rows
        ]
    )


@router.get("/admin/users")
async def list_users(
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    users = (await db.execute(select(User).order_by(User.created_at))).scalars().all()
    orgs = {str(o.id): o.name for o in (await db.execute(select(Organization))).scalars().all()}
    return ok(
        [
            {
                **_user_payload(u),
                "is_active": u.is_active,
                "token_version": u.token_version,
                "subsidiary_name": orgs.get(str(u.subsidiary_id), "集团总部") if u.subsidiary_id else "集团总部",
                "dept_name": orgs.get(str(u.dept_id), "—") if u.dept_id else "—",
            }
            for u in users
        ]
    )


@router.post("/admin/users/{user_id}/disable")
async def disable_user(
    user_id: uuid.UUID,
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(User, user_id)
    if not user:
        raise AppError("用户不存在", code=404, status_code=404)
    user.is_active = False
    user.token_version += 1  # 旧 JWT 立即失效（下次请求即 401）
    await db.commit()
    return ok({"user_id": str(user.id), "token_version": user.token_version}, message="账号已停用，旧凭证已吊销")


@router.post("/admin/users/{user_id}/enable")
async def enable_user(
    user_id: uuid.UUID,
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(User, user_id)
    if not user:
        raise AppError("用户不存在", code=404, status_code=404)
    user.is_active = True
    user.token_version += 1
    await db.commit()
    return ok({"user_id": str(user.id), "token_version": user.token_version}, message="账号已启用")


@router.get("/admin/overview")
async def admin_overview(
    ctx: UserContext = Depends(require_roles("platform_admin", "dept_admin")),
    db: AsyncSession = Depends(get_db),
):
    async def count(stmt):
        return (await db.execute(stmt)).scalar_one()

    data = {
        "users": await count(select(func.count()).select_from(User)),
        "documents": await count(select(func.count()).select_from(Document)),
        "chunks": await count(select(func.count()).select_from(DocumentChunk)),
        "agents": await count(select(func.count()).select_from(Agent)),
        "open_gaps": await count(
            select(func.count()).select_from(KnowledgeGap).where(KnowledgeGap.status == "open")
        ),
        "audit_logs": await count(select(func.count()).select_from(AuditLog)),
        "pending_market": await count(
            select(func.count())
            .select_from(MarketplaceItem)
            .where(MarketplaceItem.status == "pending_review")
        ),
        "airgap_mode": settings.airgap_mode,
        "mock_local_gpu_down": settings.mock_local_gpu_down,
        "cloud_model": settings.cloud_llm_model,
        "local_model": settings.local_llm_model,
    }
    rows = (
        await db.execute(
            select(AuditLog.route_target, func.count())
            .where(AuditLog.action_type == "llm_call")
            .group_by(AuditLog.route_target)
        )
    ).all()
    data["route_stats"] = [{"route_target": r[0] or "unknown", "count": r[1]} for r in rows]
    return ok(data)
