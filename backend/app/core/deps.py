from __future__ import annotations

import uuid

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.response import AppError
from app.core.security import decode_access_token
from app.db.models import User


class UserContext:
    """请求人实时权限上下文：工具双层鉴权与检索 Pre-filter 的唯一依据。"""

    def __init__(self, user: User):
        self.id: uuid.UUID = user.id
        self.username: str = user.username
        self.name: str = user.name
        self.employee_no: str = user.employee_no
        self.role: str = user.role
        self.subsidiary_id: uuid.UUID | None = user.subsidiary_id
        self.dept_id: uuid.UUID | None = user.dept_id
        self.clearance_level: str = user.clearance_level
        self.is_hq_global_admin: bool = user.is_hq_global_admin

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "username": self.username,
            "name": self.name,
            "employee_no": self.employee_no,
            "role": self.role,
            "subsidiary_id": str(self.subsidiary_id) if self.subsidiary_id else None,
            "dept_id": str(self.dept_id) if self.dept_id else None,
            "clearance_level": self.clearance_level,
            "is_hq_global_admin": self.is_hq_global_admin,
        }

    @property
    def watermark_text(self) -> str:
        return f"{self.name} {self.employee_no}"


async def get_current_user(
    request: Request, db: AsyncSession = Depends(get_db)
) -> UserContext:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise AppError("未登录或登录已失效", code=401, status_code=401)
    token = auth.removeprefix("Bearer ").strip()
    try:
        payload = decode_access_token(token)
    except Exception:
        raise AppError("登录凭证无效或已过期", code=401, status_code=401)

    user = await db.get(User, uuid.UUID(payload["sub"]))
    if not user or not user.is_active:
        raise AppError("账号已停用，请联系管理员", code=401, status_code=401)
    # 停用/调岗自增 token_version 后，旧 JWT 立即失效（无需等待 Redis）
    if int(payload.get("tv", -1)) != user.token_version:
        raise AppError("登录凭证已被吊销，请重新登录", code=401, status_code=401)

    # 审计员：所有非 GET 写接口统一拦截
    if user.role == "auditor" and request.method not in ("GET", "HEAD", "OPTIONS"):
        raise AppError("合规审计端为只读视角，禁止执行任何写操作", code=403, status_code=403)

    return UserContext(user)


async def get_raw_user(
    request: Request, db: AsyncSession = Depends(get_db)
) -> User:
    ctx = await get_current_user(request, db)
    return await db.get(User, ctx.id)


def require_roles(*roles: str):
    async def _checker(ctx: UserContext = Depends(get_current_user)) -> UserContext:
        if ctx.role not in roles:
            raise AppError("当前账号无权访问该功能", code=403, status_code=403)
        return ctx

    return _checker
