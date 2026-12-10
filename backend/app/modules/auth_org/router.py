from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.audit import write_audit
from app.core.database import get_db
from app.core.deps import UserContext, get_current_user, require_roles
from app.core.response import AppError, ok
from app.core.security import create_access_token, hash_password, verify_password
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
        "email": user.email,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "role": user.role,
        "subsidiary_id": str(user.subsidiary_id) if user.subsidiary_id else None,
        "dept_id": str(user.dept_id) if user.dept_id else None,
        "clearance_level": user.clearance_level,
        "is_hq_global_admin": user.is_hq_global_admin,
        "views": VIEW_BY_ROLE.get(user.role, ["portal"]),
    }


CLEARANCE_DESC = {
    "public": "公开级：可查阅全员可见的公开资料",
    "internal": "内部级：可查阅本公司内部资料（不含机密）",
    "confidential": "机密级：可查阅本公司机密文档（下载需审批）",
}


async def _clear_auth_cache(user_id) -> None:
    """防御性清理 Redis 权限缓存（若部署环境启用了 user_auth:* 缓存层）。

    本项目 token_version 走数据库直查（deps.get_current_user），旧 JWT 已可
    即时吊销；此函数保证未来引入 Redis 缓存层时语义不回退。
    """
    try:
        from app.core.redis import get_redis

        r = get_redis()
        if r is not None:
            await r.delete(f"user_auth:{user_id}")
    except Exception as exc:  # noqa: BLE001
        print(f"[auth] 清理用户权限缓存失败（不影响 token_version 吊销）：{exc}")


def _validate_password(password: str) -> str:
    """密码强度：至少 8 位且同时包含字母与数字。"""
    if len(password) < 8 or not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise AppError("密码至少 8 位且必须同时包含字母与数字", code="WEAK_PASSWORD", status_code=400)
    return password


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
    from datetime import datetime, timezone

    user.last_login_at = datetime.now(timezone.utc)
    await db.commit()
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


# ==================== 用户生命周期：开户 / 编辑 / 重置密码 / 个人中心 ====================

ALLOWED_ROLES = {"user", "developer", "dept_admin", "platform_admin", "auditor", "de_owner"}


class UserCreateBody(BaseModel):
    employee_no: str
    name: str
    email: str | None = None
    subsidiary_id: uuid.UUID | None = None
    dept_id: uuid.UUID | None = None
    role: str = "user"
    password: str
    clearance_level: str = "internal"


class UserUpdateBody(BaseModel):
    name: str | None = None
    email: str | None = None
    subsidiary_id: uuid.UUID | None = None
    dept_id: uuid.UUID | None = None
    role: str | None = None
    clearance_level: str | None = None


class ResetPasswordBody(BaseModel):
    new_password: str


class ChangePasswordBody(BaseModel):
    old_password: str
    new_password: str


@router.post("/admin/users")
async def create_user(
    body: UserCreateBody,
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    """管理员开户：工号即登录账号（employee_no 同时作为 username），不开放匿名注册。"""
    _validate_password(body.password)
    if body.role not in ALLOWED_ROLES:
        raise AppError(f"角色非法，仅支持 {sorted(ALLOWED_ROLES)}", code=400, status_code=400)
    dup_no = (
        await db.execute(select(User).where(User.employee_no == body.employee_no.strip()))
    ).scalar_one_or_none()
    if dup_no:
        raise AppError("工号已存在", code="DUPLICATE_EMPLOYEE_NO", status_code=409)
    if body.email:
        dup_mail = (
            await db.execute(select(User).where(User.email == body.email.strip().lower()))
        ).scalar_one_or_none()
        if dup_mail:
            raise AppError("邮箱已被占用", code="DUPLICATE_EMAIL", status_code=409)
    user = User(
        username=body.employee_no.strip(),
        employee_no=body.employee_no.strip(),
        name=body.name.strip(),
        email=(body.email or "").strip().lower() or None,
        subsidiary_id=body.subsidiary_id,
        dept_id=body.dept_id,
        role=body.role,
        clearance_level=body.clearance_level,
        password_hash=hash_password(body.password),
        is_active=True,
    )
    db.add(user)
    await db.commit()
    await write_audit(db, action_type="admin_user_create", user=ctx, target_id=str(user.id),
                      request={"employee_no": user.employee_no, "role": user.role}, response={"created": True})
    await db.commit()
    return ok({"id": str(user.id), "employee_no": user.employee_no, "username": user.username}, message="员工账号已创建")


@router.patch("/admin/users/{user_id}")
async def update_user(
    user_id: uuid.UUID,
    body: UserUpdateBody,
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    """编辑用户：归属/角色/密级任一变化即自增 token_version 并清理权限缓存（旧 JWT 立即吊销）。"""
    user = await db.get(User, user_id)
    if not user:
        raise AppError("用户不存在", code=404, status_code=404)
    if body.role is not None and body.role not in ALLOWED_ROLES:
        raise AppError(f"角色非法，仅支持 {sorted(ALLOWED_ROLES)}", code=400, status_code=400)
    if body.email is not None and body.email.strip():
        dup_mail = (
            await db.execute(
                select(User).where(User.email == body.email.strip().lower(), User.id != user.id)
            )
        ).scalar_one_or_none()
        if dup_mail:
            raise AppError("邮箱已被占用", code="DUPLICATE_EMAIL", status_code=409)

    sensitive_changed = (
        (body.role is not None and body.role != user.role)
        or (body.subsidiary_id is not None and body.subsidiary_id != user.subsidiary_id)
        or (body.dept_id is not None and body.dept_id != user.dept_id)
        or (body.clearance_level is not None and body.clearance_level != user.clearance_level)
    )
    if body.name is not None:
        user.name = body.name.strip()
    if body.email is not None:
        user.email = body.email.strip().lower() or None
    if body.subsidiary_id is not None:
        user.subsidiary_id = body.subsidiary_id
    if body.dept_id is not None:
        user.dept_id = body.dept_id
    if body.role is not None:
        user.role = body.role
    if body.clearance_level is not None:
        user.clearance_level = body.clearance_level
    if sensitive_changed:
        user.token_version += 1  # 调岗/改角色/改密级：旧 JWT 立即失效
        await _clear_auth_cache(user.id)
    await db.commit()
    await write_audit(db, action_type="admin_user_update", user=ctx, target_id=str(user.id),
                      request=body.model_dump(exclude_none=True), response={"sensitive_changed": sensitive_changed})
    await db.commit()
    return ok(
        {"user_id": str(user.id), "token_version": user.token_version, "sensitive_changed": sensitive_changed},
        message="已更新，权限变更已即时生效" if sensitive_changed else "已更新",
    )


@router.post("/admin/users/{user_id}/reset-password")
async def reset_password(
    user_id: uuid.UUID,
    body: ResetPasswordBody,
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    _validate_password(body.new_password)
    user = await db.get(User, user_id)
    if not user:
        raise AppError("用户不存在", code=404, status_code=404)
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    await _clear_auth_cache(user.id)
    await db.commit()
    await write_audit(db, action_type="admin_user_reset_password", user=ctx, target_id=str(user.id),
                      request={"reset": True}, response={"token_version": user.token_version})
    await db.commit()
    return ok({"user_id": str(user.id), "token_version": user.token_version}, message="密码已重置，该用户所有旧凭证已吊销")


@router.get("/auth/me/profile")
async def my_profile(
    ctx: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """个人中心：身份与权限边界只读视图（所有已登录角色可用）。"""
    user = await db.get(User, ctx.id)
    org = await db.get(Organization, user.subsidiary_id) if user.subsidiary_id else None
    dept = await db.get(Organization, user.dept_id) if user.dept_id else None
    return ok(
        {
            **_user_payload(user),
            "subsidiary_name": org.name if org else "集团总部",
            "dept_name": dept.name if dept else "—",
            "clearance_desc": CLEARANCE_DESC.get(user.clearance_level, user.clearance_level),
            "is_hq_global_admin": user.is_hq_global_admin,
        }
    )


@router.post("/auth/me/change-password")
async def change_password(
    body: ChangePasswordBody,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _validate_password(body.new_password)
    user = await db.get(User, ctx.id)
    if not user or not verify_password(body.old_password, user.password_hash or ""):
        raise AppError("原密码不正确", code=400, status_code=400)
    if verify_password(body.new_password, user.password_hash):
        raise AppError("新密码不能与原密码相同", code=400, status_code=400)
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    await _clear_auth_cache(user.id)
    await db.commit()
    await write_audit(db, action_type="user_change_password", user=ctx, target_id=str(user.id),
                      request={"self": True}, response={"token_version": user.token_version})
    await db.commit()
    return ok({"token_version": user.token_version}, message="密码已修改，请使用新密码重新登录")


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
