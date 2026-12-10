"""用户生命周期验收：开户 / 编辑 / 重置密码 / 个人中心 / RBAC。"""

from __future__ import annotations

import uuid

import httpx
import pytest_asyncio

from app.core.database import SessionLocal
from app.db.models import AuditLog, User
from tests.conftest import auth, login, temp_user

EMP_PREFIX = "HC-TEST-"


@pytest_asyncio.fixture(autouse=True)
async def cleanup_users():
    yield
    from sqlalchemy import delete, select

    async with SessionLocal() as db:
        ids = [
            r.id
            for r in (
                await db.execute(
                    select(User).where(User.employee_no.startswith(EMP_PREFIX))
                )
            ).scalars()
        ]
        if ids:
            # 审计日志外键引用用户，先清理审计再删账号
            await db.execute(delete(AuditLog).where(AuditLog.user_id.in_(ids)))
            await db.execute(delete(User).where(User.id.in_(ids)))
            await db.commit()


async def _create_test_user(client: httpx.AsyncClient, admin: str, **overrides) -> httpx.Response:
    body = {
        "employee_no": f"{EMP_PREFIX}{uuid.uuid4().hex[:8]}",
        "name": "测试员工",
        "email": f"{uuid.uuid4().hex[:8]}@test.huachen.com",
        "role": "user",
        "password": "Init12345",
        "clearance_level": "internal",
    }
    body.update(overrides)
    return await client.post(
        "/api/v1/admin/users", headers=auth(admin), json=body
    )


# ------------------------------------------- 1. 开户：新账号可登录 + 唯一性
async def test_1_create_user_and_login(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    email = f"{uuid.uuid4().hex[:8]}@test.huachen.com"
    resp = await _create_test_user(client, admin, email=email)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["username"] == data["employee_no"]  # 工号即登录账号

    # 新账号立即登录成功
    token = (
        await client.post(
            "/api/v1/auth/login",
            json={"username": data["employee_no"], "password": "Init12345"},
        )
    ).json()["data"]["token"]
    assert token
    me = (await client.get("/api/v1/auth/me", headers=auth(token))).json()["data"]
    assert me["employee_no"] == data["employee_no"]

    # 重复工号 → 409
    resp = await _create_test_user(client, admin, employee_no=data["employee_no"])
    assert resp.status_code == 409

    # 重复邮箱 → 409
    resp = await _create_test_user(client, admin, email=email)
    assert resp.status_code == 409

    # 弱密码 → 400
    resp = await _create_test_user(client, admin, password="12345678")
    assert resp.status_code == 400


# ------------------------------------------- 2. 编辑/重置密码后旧 JWT 立即失效
async def test_2_edit_and_reset_invalidate_jwt(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    created = (await _create_test_user(client, admin)).json()["data"]
    emp_no = created["employee_no"]
    user_id = created["id"]

    token = (
        await client.post(
            "/api/v1/auth/login", json={"username": emp_no, "password": "Init12345"}
        )
    ).json()["data"]["token"]

    # 2.1 改角色 → 旧 JWT 立即 401
    resp = await client.patch(
        f"/api/v1/admin/users/{user_id}",
        headers=auth(admin),
        json={"role": "developer"},
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["sensitive_changed"] is True
    resp = await client.get("/api/v1/auth/me", headers=auth(token))
    assert resp.status_code == 401, "改角色后旧 JWT 必须立即失效"

    # 重新登录拿新 token，再测重置密码
    token2 = (
        await client.post(
            "/api/v1/auth/login", json={"username": emp_no, "password": "Init12345"}
        )
    ).json()["data"]["token"]
    resp = await client.post(
        f"/api/v1/admin/users/{user_id}/reset-password",
        headers=auth(admin),
        json={"new_password": "Reset99887"},
    )
    assert resp.status_code == 200

    # 2.2 旧 JWT 失效 + 旧密码不能登录，新密码可以
    assert (
        await client.get("/api/v1/auth/me", headers=auth(token2))
    ).status_code == 401
    assert (
        await client.post(
            "/api/v1/auth/login", json={"username": emp_no, "password": "Init12345"}
        )
    ).status_code == 401
    new_login = await client.post(
        "/api/v1/auth/login", json={"username": emp_no, "password": "Reset99887"}
    )
    assert new_login.status_code == 200


# ------------------------------------------- 3. 员工自助改密
async def test_3_self_change_password(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    created = (await _create_test_user(client, admin)).json()["data"]
    emp_no = created["employee_no"]

    token = (
        await client.post(
            "/api/v1/auth/login", json={"username": emp_no, "password": "Init12345"}
        )
    ).json()["data"]["token"]

    # profile 可读（所有已登录角色）
    profile = (
        await client.get("/api/v1/auth/me/profile", headers=auth(token))
    ).json()["data"]
    assert profile["employee_no"] == emp_no
    assert profile["clearance_desc"]  # 权限边界说明
    assert "subsidiary_name" in profile and "last_login_at" in profile

    # 弱新密码 → 400；错原密码 → 400
    assert (
        await client.post(
            "/api/v1/auth/me/change-password",
            headers=auth(token),
            json={"old_password": "Init12345", "new_password": "abc"},
        )
    ).status_code == 400
    assert (
        await client.post(
            "/api/v1/auth/me/change-password",
            headers=auth(token),
            json={"old_password": "Wrong0000", "new_password": "NewPass123"},
        )
    ).status_code == 400

    # 改密成功 → 旧 JWT 失效 + 旧密码不能登录
    resp = await client.post(
        "/api/v1/auth/me/change-password",
        headers=auth(token),
        json={"old_password": "Init12345", "new_password": "NewPass123"},
    )
    assert resp.status_code == 200
    assert (
        await client.get("/api/v1/auth/me", headers=auth(token))
    ).status_code == 401
    assert (
        await client.post(
            "/api/v1/auth/login", json={"username": emp_no, "password": "Init12345"}
        )
    ).status_code == 401
    assert (
        await client.post(
            "/api/v1/auth/login", json={"username": emp_no, "password": "NewPass123"}
        )
    ).status_code == 200


# ------------------------------------------- 4. RBAC：auditor 与普通员工 403
async def test_4_rbac_write_blocked(client: httpx.AsyncClient, temp_user: tuple):
    auditor = await login(client, "auditor_hq", "Audit@123")
    resp = await _create_test_user(client, auditor)
    assert resp.status_code == 403, "审计员不得调用开户接口"

    # 普通员工同样 403
    user, user_token = temp_user
    resp = await _create_test_user(client, user_token)
    assert resp.status_code == 403
    # 编辑与重置密码同样被拦截
    assert (
        await client.patch(
            "/api/v1/admin/users/00000000-0000-0000-0000-000000000000",
            headers=auth(user_token),
            json={"name": "x"},
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/admin/users/00000000-0000-0000-0000-000000000000/reset-password",
            headers=auth(user_token),
            json={"new_password": "Whatever123"},
        )
    ).status_code == 403
