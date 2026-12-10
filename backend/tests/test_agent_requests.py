"""市场需求闭环验收：心愿单 / +1 附议 / 智能体反馈 / 认领 / 指派 / RBAC。"""

from __future__ import annotations

import uuid

import httpx
import pytest_asyncio
from sqlalchemy import delete, select

from app.core.database import SessionLocal
from app.db.models import AgentRequest, AgentRequestVote, InAppNotification, User
from tests.conftest import auth, find_agent, login

TITLE_PREFIX = "E2E-需求-"


@pytest_asyncio.fixture(autouse=True)
async def cleanup():
    yield
    async with SessionLocal() as db:
        reqs = (
            await db.execute(select(AgentRequest).where(AgentRequest.title.startswith(TITLE_PREFIX)))
        ).scalars().all()
        if reqs:
            ids = [r.id for r in reqs]
            await db.execute(delete(AgentRequestVote).where(AgentRequestVote.request_id.in_(ids)))
            await db.execute(
                delete(InAppNotification).where(InAppNotification.ref_id.in_(ids))
            )
            await db.execute(delete(AgentRequest).where(AgentRequest.id.in_(ids)))
        await db.commit()


async def _submit_wish(client: httpx.AsyncClient, token: str, title: str, **kw) -> dict:
    resp = await client.post(
        "/api/v1/market/requests",
        headers=auth(token),
        json={"request_type": "new_agent", "title": title, "description": kw.pop("description", "业务场景描述"), **kw},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


async def _notices_of(db, request_id) -> list[InAppNotification]:
    return list(
        (
            await db.execute(
                select(InAppNotification).where(InAppNotification.ref_id == request_id)
            )
        ).scalars()
    )


# ---------------------------------------- 1. 新需求：默认 1 票，不群发通知
async def test_1_new_agent_no_broadcast(client: httpx.AsyncClient):
    emp = await login(client, "fin_subb", "Fin@123")
    data = await _submit_wish(client, emp, f"{TITLE_PREFIX}差旅报销自动审核助手")
    assert data["vote_count"] == 1
    assert data["status"] == "open"

    async with SessionLocal() as db:
        notices = await _notices_of(db, uuid.UUID(data["id"]))
        assert notices == [], "新需求严禁给任何人生成待办通知"


# ---------------------------------------- 2. +1 附议切换与跨子公司隔离
async def test_2_vote_toggle_and_isolation(client: httpx.AsyncClient):
    emp_b = await login(client, "fin_subb", "Fin@123")
    admin = await login(client, "admin_hq", "Admin@123")
    dev_a = await login(client, "dev_suba", "Dev@123")

    # 造一名同子公司（B）员工
    orgs = (await client.get("/api/v1/orgs", headers=auth(admin))).json()["data"]
    sub_b = next(o for o in orgs if "B" in o["name"] and o["org_type"] == "subsidiary")
    emp_no = f"B2-{uuid.uuid4().hex[:6]}"
    created = (
        await client.post(
            "/api/v1/admin/users",
            headers=auth(admin),
            json={
                "employee_no": emp_no,
                "name": "子公司B同事",
                "subsidiary_id": sub_b["id"],
                "role": "user",
                "password": "Passw0rd8",
            },
        )
    ).json()["data"]
    try:
        emp_b2 = (
            await client.post(
                "/api/v1/auth/login", json={"username": emp_no, "password": "Passw0rd8"}
            )
        ).json()["data"]["token"]

        data = await _submit_wish(client, emp_b, f"{TITLE_PREFIX}合同台账月度巡检")

        # 同子公司同事 +1 → 2；再投取消 → 1
        v = (
            await client.post(f"/api/v1/market/requests/{data['id']}/vote", headers=auth(emp_b2))
        ).json()["data"]
        assert v["vote_count"] == 2 and v["has_voted"] is True
        v = (
            await client.post(f"/api/v1/market/requests/{data['id']}/vote", headers=auth(emp_b2))
        ).json()["data"]
        assert v["vote_count"] == 1 and v["has_voted"] is False

        # 子公司A开发者看不到子公司B的公司级需求，且无法投票
        visible = (await client.get("/api/v1/market/requests", headers=auth(dev_a))).json()["data"]
        assert all(r["id"] != data["id"] for r in visible), "跨子公司不可见非集团级需求"
        resp = await client.post(f"/api/v1/market/requests/{data['id']}/vote", headers=auth(dev_a))
        assert resp.status_code == 403
    finally:
        async with SessionLocal() as db:
            u = (
                await db.execute(select(User).where(User.employee_no == emp_no))
            ).scalar_one_or_none()
            if u:
                await db.execute(
                    delete(InAppNotification).where(InAppNotification.recipient_id == u.id)
                )
                await db.delete(u)
                await db.commit()


# ---------------------------------------- 3. 智能体反馈直达作者
async def test_3_feedback_routes_to_owner(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度")
    resp = await client.post(
        "/api/v1/market/requests",
        headers=auth(dev),
        json={
            "request_type": "agent_feedback",
            "title": f"{TITLE_PREFIX}希望引用片段支持折叠",
            "description": "答案较长时引用太占屏",
            "target_agent_id": agent["id"],
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["status"] == "claimed", "反馈直达作者应视为已认领待处理"

    async with SessionLocal() as db:
        req = await db.get(AgentRequest, uuid.UUID(data["id"]))
        assert str(req.assignee_id) == agent["owner_id"], "反馈必须自动绑定智能体作者"
        notices = await _notices_of(db, uuid.UUID(data["id"]))
        assert len(notices) == 1
        assert notices[0].category == "agent_feedback"
        assert str(notices[0].recipient_id) == agent["owner_id"], "仅作者收到反馈通知"


# ---------------------------------------- 4. 认领与防重复
async def test_4_claim_exclusive(client: httpx.AsyncClient):
    emp = await login(client, "fin_subb", "Fin@123")
    dev = await login(client, "dev_suba", "Dev@123")
    data = await _submit_wish(client, emp, f"{TITLE_PREFIX}供应商准入查询机器人")

    resp = await client.post(f"/api/v1/studio/requests/{data['id']}/claim", headers=auth(dev))
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == "claimed"

    # 重复认领 → 409
    resp = await client.post(f"/api/v1/studio/requests/{data['id']}/claim", headers=auth(dev))
    assert resp.status_code == 409


# ---------------------------------------- 5. 指派通知 + 结单通知
async def test_5_assign_and_close_notify(client: httpx.AsyncClient):
    emp = await login(client, "fin_subb", "Fin@123")
    admin = await login(client, "admin_hq", "Admin@123")
    dev = await login(client, "dev_suba", "Dev@123")
    data = await _submit_wish(client, emp, f"{TITLE_PREFIX}图纸变更提醒智能体")

    # admin 指派给 dev_suba → 仅 dev_suba 收到「需求派单」
    dev_id = (await client.get("/api/v1/auth/me", headers=auth(dev))).json()["data"]["id"]
    resp = await client.post(
        f"/api/v1/admin/requests/{data['id']}/assign",
        headers=auth(admin),
        json={"assignee_id": dev_id},
    )
    assert resp.status_code == 200, resp.text
    async with SessionLocal() as db:
        notices = await _notices_of(db, uuid.UUID(data["id"]))
        assert len(notices) == 1 and notices[0].category == "agent_request_assign"
        assert str(notices[0].recipient_id) == dev_id

    # 负责人结单 → 提交人收到「结果通知」
    resp = await client.patch(
        f"/api/v1/studio/requests/{data['id']}/status",
        headers=auth(dev),
        json={"status": "resolved", "reply_note": "智能体已上线，欢迎试用"},
    )
    assert resp.status_code == 200
    async with SessionLocal() as db:
        emp_id = (
            await db.execute(select(User).where(User.username == "fin_subb"))
        ).scalar_one().id
        notices = await _notices_of(db, uuid.UUID(data["id"]))
        assert len(notices) == 2
        result_notice = notices[-1]
        assert result_notice.category == "agent_request_result"
        assert result_notice.recipient_id == emp_id


# ---------------------------------------- 6. RBAC
async def test_6_rbac(client: httpx.AsyncClient):
    emp = await login(client, "fin_subb", "Fin@123")
    auditor = await login(client, "auditor_hq", "Audit@123")

    # 普通员工访问工作室接口 → 403
    assert (
        await client.get("/api/v1/studio/requests", headers=auth(emp))
    ).status_code == 403
    # auditor 只读：GET admin 视图 200，写操作 403
    assert (
        await client.get("/api/v1/admin/requests", headers=auth(auditor))
    ).status_code == 200
    assert (
        await client.post(
            "/api/v1/admin/requests/00000000-0000-0000-0000-000000000000/assign",
            headers=auth(auditor),
            json={"assignee_id": "00000000-0000-0000-0000-000000000000"},
        )
    ).status_code == 403
