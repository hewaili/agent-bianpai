"""工作室创建人隔离验收：草稿仅创建人可见/可改，他人直连 ID 返回 403。"""

from __future__ import annotations

import uuid

import httpx

from app.core.database import SessionLocal
from app.db.models import Workflow
from tests.conftest import auth, login
from tests.e2e_acceptance.helpers import e2e_name


async def _create_agent(client: httpx.AsyncClient, token: str, name: str) -> dict:
    resp = await client.post(
        "/api/v1/agents",
        headers=auth(token),
        json={"name": name, "description": "owner isolation"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


async def _create_workflow(client: httpx.AsyncClient, token: str, name: str) -> dict:
    resp = await client.post(
        "/api/v1/workflows",
        headers=auth(token),
        json={"name": name, "description": "owner isolation"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


async def _delete_workflow(workflow_id: str) -> None:
    async with SessionLocal() as db:
        wf = await db.get(Workflow, uuid.UUID(workflow_id))
        if wf:
            await db.delete(wf)
            await db.commit()


async def test_owner_isolation_agent_and_workflow_drafts(client: httpx.AsyncClient):
    dev_a = await login(client, "dev_suba", "Dev@123")
    dev_b = await login(client, "legal_hq", "Legal@123")
    employee = await login(client, "fin_subb", "Fin@123")

    agent = await _create_agent(client, dev_a, e2e_name("隔离草稿智能体"))
    workflow = await _create_workflow(client, dev_a, e2e_name("隔离草稿工作流"))
    try:
        # A 的工作室列表能看到自己的草稿
        mine_a = (await client.get("/api/v1/agents?scope=mine", headers=auth(dev_a))).json()["data"]
        assert any(a["id"] == agent["id"] for a in mine_a)
        wf_a = (
            await client.get("/api/v1/workflows?scope=mine", headers=auth(dev_a))
        ).json()["data"]
        assert any(w["id"] == workflow["id"] for w in wf_a)

        # B 的工作室列表不得出现 A 的草稿
        mine_b = (await client.get("/api/v1/agents?scope=mine", headers=auth(dev_b))).json()["data"]
        assert all(a["id"] != agent["id"] for a in mine_b)
        wf_b = (
            await client.get("/api/v1/workflows?scope=mine", headers=auth(dev_b))
        ).json()["data"]
        assert all(w["id"] != workflow["id"] for w in wf_b)

        # 「导入工作流」只允许本人或他人已发布，不得出现 A 的草稿
        imp = (
            await client.get("/api/v1/workflows?scope=importable", headers=auth(dev_b))
        ).json()["data"]
        assert all(w["id"] != workflow["id"] for w in imp)

        # 员工工作台只返回已发布，不得出现任何草稿
        published = (
            await client.get("/api/v1/agents?scope=published", headers=auth(employee))
        ).json()["data"]
        assert all(a["id"] != agent["id"] for a in published)
        assert all(a["status"] == "published" for a in published)

        # B 直连 ID 查看/修改 A 的草稿 → 403
        assert (
            await client.get(f"/api/v1/agents/{agent['id']}", headers=auth(dev_b))
        ).status_code == 403
        assert (
            await client.put(
                f"/api/v1/agents/{agent['id']}",
                headers=auth(dev_b),
                json={"name": "非法改名"},
            )
        ).status_code == 403
        assert (
            await client.get(f"/api/v1/workflows/{workflow['id']}", headers=auth(dev_b))
        ).status_code == 403
        assert (
            await client.put(
                f"/api/v1/workflows/{workflow['id']}",
                headers=auth(dev_b),
                json={"name": "非法改名"},
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/workflows/{workflow['id']}/test-run",
                headers=auth(dev_b),
                json={"query": "越权试运行"},
            )
        ).status_code == 403

        # A 发布后，B 仍不能修改，也不能试运行
        pub = await client.post(
            f"/api/v1/workflows/{workflow['id']}/publish", headers=auth(dev_a)
        )
        assert pub.status_code == 200, pub.text
        assert (
            await client.put(
                f"/api/v1/workflows/{workflow['id']}",
                headers=auth(dev_b),
                json={"name": "非法改名"},
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/workflows/{workflow['id']}/test-run",
                headers=auth(dev_b),
                json={"query": "越权试运行"},
            )
        ).status_code == 403

        agent_pub = await client.post(
            f"/api/v1/agents/{agent['id']}/publish", headers=auth(dev_a)
        )
        assert agent_pub.status_code == 200, agent_pub.text
        assert (
            await client.put(
                f"/api/v1/agents/{agent['id']}",
                headers=auth(dev_b),
                json={"name": "非法改名"},
            )
        ).status_code == 403

        # 平台管理员可对他人草稿做管理性删除（放行分支）
        admin = await login(client, "admin_hq", "Admin@123")
        managed = await _create_agent(client, dev_a, e2e_name("管理代管草稿"))
        assert (
            await client.delete(f"/api/v1/agents/{managed['id']}", headers=auth(admin))
        ).status_code == 200
    finally:
        async with SessionLocal() as db:
            # 若断言提前失败，仍清理智能体，避免污染后续用例
            from app.db.models import Agent

            row = await db.get(Agent, uuid.UUID(agent["id"]))
            if row:
                row.current_version_id = None
                await db.flush()
                await db.delete(row)
                await db.commit()
        await _delete_workflow(workflow["id"])
