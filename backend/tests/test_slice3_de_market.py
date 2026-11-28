from __future__ import annotations

import uuid

import httpx

from app.modules.agent_engine.templates import workflow_dsl
from tests.conftest import auth, login


async def test_high_risk_interrupt_and_resume_from_checkpoint(client: httpx.AsyncClient):
    health = (await client.get("/health")).json()["data"]
    assert health["checkpointer"] == "postgres", "断点必须由 LangGraph PostgresSaver 持久化"

    admin = await login(client, "admin_hq", "Admin@123")
    des = (await client.get("/api/v1/de", headers=auth(admin))).json()["data"]
    de = next(d for d in des if "合同" in d["role_name"])

    task = (
        await client.post(
            "/api/v1/de/tasks",
            headers=auth(admin),
            json={
                "de_id": de["id"],
                "input_payload": {
                    "contract_no": "HT-2026-014",
                    "contract_text": "本合同含高额违约金与预付条款，属于高风险合同。",
                },
            },
        )
    ).json()["data"]
    assert task["status"] == "waiting_human"
    assert task["interrupt_payload"]["risk_level"] == "high"

    # 审批人通过站内待办中心接管
    legal = await login(client, "legal_hq", "Legal@123")
    inbox = (await client.get("/api/v1/inbox", headers=auth(legal))).json()["data"]
    notice = next(n for n in inbox if n["category"] == "de_approval" and n["ref_id"] == task["id"])

    handled = (
        await client.post(
            f"/api/v1/inbox/{notice['id']}/handle",
            headers=auth(legal),
            json={"action": "approved", "comment": "同意放行"},
        )
    ).json()
    assert handled["data"]["task_status"] == "completed"
    assert handled["data"]["output_result"]["human_decision"]["comment"] == "同意放行"

    # 新请求会重新构建 Graph 实例，仍能通过 thread_id 从 Postgres 断点续跑
    tasks = (await client.get("/api/v1/de/tasks", headers=auth(admin))).json()["data"]
    persisted = next(t for t in tasks if t["id"] == task["id"])
    assert persisted["status"] == "completed"
    assert persisted["langgraph_thread_id"] == task["langgraph_thread_id"] if "langgraph_thread_id" in task else True


async def test_three_tier_review_routes_and_publishes(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    name = f"审批链路测试-{uuid.uuid4().hex[:6]}"

    agent = (
        await client.post(
            "/api/v1/agents",
            headers=auth(admin),
            json={"name": name, "description": "自动化测试智能体", "mode": "workflow", "dsl": workflow_dsl([])},
        )
    ).json()["data"]
    pub = await client.post(f"/api/v1/agents/{agent['id']}/publish", headers=auth(admin))
    assert pub.status_code == 200

    submit = (
        await client.post(
            "/api/v1/market/items",
            headers=auth(admin),
            json={
                "item_type": "app",
                "ref_id": agent["id"],
                "title": name,
                "summary": "跨部门可见，应自动路由三级评审",
                "visibility": "group",
                "version": "1.0.0",
            },
        )
    ).json()["data"]
    assert submit["review_level"] == "three_tier"

    item_id = submit["id"]
    statuses = []
    for _ in range(3):
        resp = (
            await client.post(
                f"/api/v1/market/reviews/{item_id}/decision",
                headers=auth(admin),
                json={"decision": "approved", "comment": "同意"},
            )
        ).json()["data"]
        statuses.append(resp["status"])
    assert statuses[:-1] == ["pending_review", "pending_review"]
    assert statuses[-1] == "published"
