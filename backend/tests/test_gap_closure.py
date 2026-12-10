"""验收遗留项补齐验收：L-01 版本回滚 / L-05 限流熔断 / L-07 超时升级 / L-08a 评价 / L-08b 健康 / L-06 评测报告。"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest_asyncio

from app.core.database import SessionLocal
from app.db.models import (
    Agent,
    AgentVersion,
    InAppNotification,
    MarketplaceItem,
    MarketFeedback,
    Tool,
    WorkflowTestSet,
    Workflow,
)
from app.modules.digital_employee.scheduler import _escalate_stale_tasks
from tests.conftest import auth, find_agent, login

PREFIX = "GAP-"


@pytest_asyncio.fixture(autouse=True)
async def cleanup():
    yield
    from sqlalchemy import delete, select

    async with SessionLocal() as db:
        # L-01：清理测试智能体及其版本
        agents = (
            await db.execute(select(Agent).where(Agent.name.startswith(PREFIX)))
        ).scalars().all()
        if agents:
            ids = [a.id for a in agents]
            await db.execute(delete(AgentVersion).where(AgentVersion.agent_id.in_(ids)))
            await db.execute(delete(Agent).where(Agent.id.in_(ids)))
        # L-06：清理测试工作流与测试集
        wfs = (
            await db.execute(select(Workflow).where(Workflow.name.startswith(PREFIX)))
        ).scalars().all()
        if wfs:
            wids = [w.id for w in wfs]
            await db.execute(delete(WorkflowTestSet).where(WorkflowTestSet.workflow_id.in_(wids)))
            await db.execute(delete(Workflow).where(Workflow.id.in_(wids)))
        # L-08a：清理测试市场项与评价
        items = (
            await db.execute(select(MarketplaceItem).where(MarketplaceItem.title.startswith(PREFIX)))
        ).scalars().all()
        if items:
            iids = [i.id for i in items]
            await db.execute(delete(MarketFeedback).where(MarketFeedback.item_id.in_(iids)))
            await db.execute(delete(MarketplaceItem).where(MarketplaceItem.id.in_(iids)))
        # L-07：清理升级通知、恢复岗位超时配置、清理残留任务
        await db.execute(delete(InAppNotification).where(InAppNotification.category == "de_escalation"))
        from app.db.models import DETask, DigitalEmployee as DEModel

        des = (await db.execute(select(DEModel))).scalars().all()
        for d in des:
            if d.escalation_rules and "timeout_minutes" in d.escalation_rules:
                rules = dict(d.escalation_rules)
                rules.pop("timeout_minutes")
                d.escalation_rules = rules
        await db.execute(delete(DETask).where(DETask.input_payload["contract_no"].astext == "GAP-ESC-001"))
        await db.commit()


# ------------------------------------------------ L-01：版本列表 / 对比 / 回滚
async def test_l01_version_rollback(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    agent = (
        (
            await client.post(
                "/api/v1/agents",
                headers=auth(dev),
                json={
                    "name": f"{PREFIX}版本回滚-{uuid.uuid4().hex[:6]}",
                    "description": "L-01 验收",
                    "system_prompt": "你是测试助手 v1",
                    "kb_ids": [],
                },
            )
        )
        .json()["data"]
    )
    aid = agent["id"]

    # 发布后再次修改 → 产生 v2
    await client.post(f"/api/v1/agents/{aid}/publish", headers=auth(dev))
    await client.put(
        f"/api/v1/agents/{aid}",
        headers=auth(dev),
        json={"system_prompt": "你是测试助手 v2"},
    )

    # 版本列表：发布后修改产生 v2；发布版 current 仍固定在 v1（草稿改动进入 latest）
    versions = (await client.get(f"/api/v1/agents/{aid}/versions", headers=auth(dev))).json()["data"]
    assert len(versions) >= 2
    assert versions[-1]["version_no"] == 1 and versions[-1]["is_current"] is True
    assert versions[0]["is_current"] is False

    # 版本详情（对比数据源）
    v1 = (await client.get(f"/api/v1/agents/{aid}/versions/1", headers=auth(dev))).json()["data"]
    assert v1["dsl"] is not None

    # 回滚到 v2：生效配置切换
    resp = await client.post(f"/api/v1/agents/{aid}/versions/2/rollback", headers=auth(dev))
    assert resp.status_code == 200, resp.text
    current = (await client.get(f"/api/v1/agents/{aid}", headers=auth(dev))).json()["data"]
    assert current["version"] == 2

    # 再回滚回 v1，重复回滚当前版本 → 400
    assert (
        await client.post(f"/api/v1/agents/{aid}/versions/1/rollback", headers=auth(dev))
    ).status_code == 200
    assert (
        await client.post(f"/api/v1/agents/{aid}/versions/1/rollback", headers=auth(dev))
    ).status_code == 400


# ------------------------------------------------ L-05：QPS 限流 + 日配额熔断
async def test_l05_tool_rate_limit(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    tools = (await client.get("/api/v1/tools", headers=auth(dev))).json()["data"]
    tool = next((t for t in tools if not t.get("requires_internet")), tools[0])

    from app.core.redis import get_redis

    r = get_redis()
    assert r is not None, "本用例需要 Redis（6380）在线"

    async with SessionLocal() as db:
        t = await db.get(Tool, uuid.UUID(tool["id"]))
        t.qps_limit = 1
        t.daily_quota = 0
        await db.commit()
    try:
        keys = [k async for k in r.scan_iter(f"toolrl:{tool['id']}:*")]
        if keys:
            await r.delete(*keys)
        import time as _time

        body = {"params": {}}
        # QPS：预置本秒窗口已满（qps_limit=1，已有 1 次）→ 本次调用必须 429
        now = int(_time.time())
        await r.set(f"toolrl:{tool['id']}:qps:{now}", 1, ex=2)
        resp = await client.post(
            f"/api/v1/tools/{tool['id']}/test", headers=auth(dev), json=body
        )
        assert resp.status_code == 429, "本秒配额已满的调用必须被 QPS 限流拒绝"
        assert "QPS" in resp.json()["message"]

        # 正常调用（新秒窗口）应放行
        await r.delete(f"toolrl:{tool['id']}:qps:{now}")
        ok_resp = await client.post(
            f"/api/v1/tools/{tool['id']}/test", headers=auth(dev), json=body
        )
        assert ok_resp.status_code == 200, ok_resp.text

        # 日配额熔断：quota=1 且已耗尽 → 当日全部拒绝
        async with SessionLocal() as db:
            t = await db.get(Tool, uuid.UUID(tool["id"]))
            t.qps_limit = 0
            t.daily_quota = 1
            await db.commit()
        from datetime import datetime as _dt, timezone as _tz

        day = _dt.now(_tz.utc).strftime("%Y-%m-%d")
        await r.set(f"toolrl:{tool['id']}:daily:{day}", 1, ex=90000)
        resp = await client.post(
            f"/api/v1/tools/{tool['id']}/test", headers=auth(dev), json=body
        )
        assert resp.status_code == 429
        assert "配额" in resp.json()["message"]
    finally:
        async with SessionLocal() as db:
            t = await db.get(Tool, uuid.UUID(tool["id"]))
            t.qps_limit = 0
            t.daily_quota = 0
            await db.commit()
        keys = [k async for k in r.scan_iter(f"toolrl:{tool['id']}:*")]
        if keys:
            await r.delete(*keys)


# ------------------------------------------------ L-07：超时升级通知
async def test_l07_escalation(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    des = (await client.get("/api/v1/de", headers=auth(admin))).json()["data"]
    de = next(d for d in des if "合同" in d["role_name"])
    task = (
        (
            await client.post(
                "/api/v1/de/tasks",
                headers=auth(admin),
                json={
                    "de_id": de["id"],
                    "input_payload": {
                        "contract_no": "GAP-ESC-001",
                        "contract_text": "本合同含高额违约金条款，属于高风险合同，需人工确认。",
                    },
                },
            )
        )
        .json()["data"]
    )
    assert task["status"] == "waiting_human"

    from sqlalchemy import select

    from app.db.models import DETask, DigitalEmployee as DEModel

    # DB 侧 updated_at 触发器会覆盖手工回拨时间，改用 timeout_minutes=0 使任务立即视为超时
    async with SessionLocal() as db:
        de_obj = await db.get(DEModel, uuid.UUID(de["id"]))
        de_obj.escalation_rules = {**(de_obj.escalation_rules or {}), "timeout_minutes": 0}
        await db.commit()

    await _escalate_stale_tasks()

    async with SessionLocal() as db:
        notice = (
            await db.execute(
                select(InAppNotification).where(
                    InAppNotification.category == "de_escalation",
                    InAppNotification.ref_id == uuid.UUID(task["id"]),
                )
            )
        ).scalar_one_or_none()
        assert notice, "超时任务必须产生升级通知"
        assert "超时升级" in notice.title

    # 去重：再次扫描不重复通知
    await _escalate_stale_tasks()
    async with SessionLocal() as db:
        cnt = len(
            (
                await db.execute(
                    select(InAppNotification).where(
                        InAppNotification.category == "de_escalation",
                        InAppNotification.ref_id == uuid.UUID(task["id"]),
                    )
                )
            ).scalars().all()
        )
        assert cnt == 1, "同一任务只升级一次"

    # 清理：完成任务避免残留 waiting
    await client.post(
        f"/api/v1/de/tasks/{task['id']}/resume",
        headers=auth(admin),
        json={"decision": "approved", "comment": "测试放行"},
    )


# ------------------------------------------------ L-08a：市场评价
async def test_l08a_market_feedback(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    agent = await find_agent(client, admin, "制度")
    item = (
        (
            await client.post(
                "/api/v1/market/items",
                headers=auth(admin),
                json={
                    "item_type": "app",
                    "ref_id": agent["id"],
                    "title": f"{PREFIX}评价测试-{uuid.uuid4().hex[:6]}",
                    "summary": "L-08a 评价验收",
                },
            )
        )
        .json()["data"]
    )
    async with SessionLocal() as db:
        obj = await db.get(MarketplaceItem, uuid.UUID(item["id"]))
        obj.status = "published"
        await db.commit()

    # 员工评价：非法评分 400
    assert (
        await client.post(
            f"/api/v1/market/items/{item['id']}/feedback",
            headers=auth(admin),
            json={"rating": 6, "comment": "x"},
        )
    ).status_code == 400

    # 提交 5 星 → 均分 5.0
    await client.post(
        f"/api/v1/market/items/{item['id']}/feedback",
        headers=auth(admin),
        json={"rating": 5, "comment": "很好用"},
    )
    fb = (
        await client.get(f"/api/v1/market/items/{item['id']}/feedback", headers=auth(admin))
    ).json()["data"]
    assert fb["average_rating"] == 5.0 and fb["count"] == 1

    # 同人再评 = 更新（不新增）
    await client.post(
        f"/api/v1/market/items/{item['id']}/feedback",
        headers=auth(admin),
        json={"rating": 3, "comment": "改分"},
    )
    fb = (
        await client.get(f"/api/v1/market/items/{item['id']}/feedback", headers=auth(admin))
    ).json()["data"]
    assert fb["average_rating"] == 3.0 and fb["count"] == 1

    # 未上架能力不可评价
    async with SessionLocal() as db:
        obj = await db.get(MarketplaceItem, uuid.UUID(item["id"]))
        obj.status = "draft"
        await db.commit()
    assert (
        await client.post(
            f"/api/v1/market/items/{item['id']}/feedback",
            headers=auth(admin),
            json={"rating": 4},
        )
    ).status_code == 400


# ------------------------------------------------ L-08b：工具健康统计
async def test_l08b_tool_health(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    stats = (await client.get("/api/v1/tools/stats", headers=auth(dev))).json()["data"]
    assert isinstance(stats, list)
    # L-05 用例产生的调用（含 429 拒绝审计）应计入统计
    entry = next((s for s in stats if s["total"] > 0), None)
    if entry:
        assert "success_rate" in entry and "avg_latency_ms" in entry and "trend" in entry


# ------------------------------------------------ L-06：评测报告
async def test_l06_evaluate_report(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    dsl = {
        "dsl_version": "3.0",
        "mode": "workflow",
        "variables": [],
        "nodes": [
            {"id": "start", "type": "start", "position": {"x": 80, "y": 200},
             "config": {"inputs": [{"name": "query", "type": "string", "required": True}]}},
            {"id": "reply_1", "type": "reply", "position": {"x": 360, "y": 200},
             "config": {"content_template": "未找到相关内容，已登记知识缺口。",
                        "record_knowledge_gap": True}},
            {"id": "end", "type": "end", "position": {"x": 640, "y": 200}, "config": {}},
        ],
        "edges": [
            {"source": "start", "target": "reply_1"},
            {"source": "reply_1", "target": "end"},
        ],
    }
    wf = (
        (
            await client.post(
                "/api/v1/workflows",
                headers=auth(dev),
                json={"name": f"{PREFIX}评测-{uuid.uuid4().hex[:6]}", "description": "L-06", "dsl": dsl},
            )
        )
        .json()["data"]
    )
    wid = wf["id"]

    # 两个测试集：一个应通过（期望拒答文案），一个应失败（期望不存在的关键词）
    for name, kw in [("通过用例", ["未找到"]), ("失败用例", ["绝不存在的关键词XYZ"])]:
        resp = await client.post(
            f"/api/v1/workflows/{wid}/test-sets",
            headers=auth(dev),
            json={"name": name, "inputs_json": {"query": "测试问题"}, "expected_keywords": kw},
        )
        assert resp.status_code == 200, resp.text

    report = (
        (
            await client.post(
                f"/api/v1/workflows/{wid}/evaluate", headers=auth(dev)
            )
        )
        .json()["data"]
    )
    assert report["total"] == 2
    assert report["passed"] == 1
    assert report["pass_rate"] == 50.0
    failed = next(r for r in report["results"] if not r["passed"])
    assert failed["missing_keywords"] == ["绝不存在的关键词XYZ"]
