from __future__ import annotations

import httpx

from tests.conftest import auth, login


async def test_disable_user_revokes_old_jwt_immediately(client: httpx.AsyncClient, temp_user):
    user, token = temp_user
    me = await client.get("/api/v1/auth/me", headers=auth(token))
    assert me.status_code == 200

    admin = await login(client, "admin_hq", "Admin@123")
    resp = await client.post(f"/api/v1/admin/users/{user.id}/disable", headers=auth(admin))
    assert resp.status_code == 200, resp.text

    # 停用后旧 JWT 立即失效（token_version 自增），无需等待缓存过期
    expired = await client.get("/api/v1/auth/me", headers=auth(token))
    assert expired.status_code == 401, expired.text
    assert expired.json()["code"] == 401


async def test_auditor_write_interfaces_forbidden(client: httpx.AsyncClient):
    auditor = await login(client, "auditor_hq", "Audit@123")
    me = await client.get("/api/v1/auth/me", headers=auth(auditor))
    assert me.status_code == 200
    assert me.json()["data"]["views"] == ["portal", "audit"]

    write = await client.post(
        "/api/v1/kb/knowledge-bases",
        headers=auth(auditor),
        json={"name": "审计员非法写入", "classification": "internal"},
    )
    assert write.status_code == 403, write.text
    assert write.json()["code"] == 403

    audit_read = await client.get("/api/v1/audit/logs", headers=auth(auditor))
    assert audit_read.status_code == 200


async def test_developer_views_and_seed_accounts(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    me = (await client.get("/api/v1/auth/me", headers=auth(dev))).json()["data"]
    assert me["views"] == ["portal", "studio"]
    assert me["subsidiary_name"].startswith("子公司A")

    seeds = (await client.get("/api/v1/auth/seed-accounts")).json()["data"]
    assert {s["username"] for s in seeds} >= {"admin_hq", "dev_suba", "fin_subb", "auditor_hq"}
