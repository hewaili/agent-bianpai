"""M3 计费与预算验收：Token 计量入账、80% 预警去重、100% 硬拦截 429、
调高预算恢复、CSV 账单导出与 RBAC。"""
from __future__ import annotations

import uuid

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.bootstrap import ADMIN_ID, DEPT_A_RD
from app.core.database import SessionLocal
from app.core.redis import get_redis
from app.db.models import AuditLog, InAppNotification, DeptBudget
from app.modules.ai_gateway import billing_service as billing
from tests.conftest import auth, find_agent, login, parse_sse

MONTH = billing.current_month()


@pytest.fixture(autouse=True)
def mock_llm(monkeypatch):
    """强制 Mock 适配器 + 固定云端模型名，保证计量结果确定且离线可跑。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "use_mock_adapters", True)
    monkeypatch.setattr(settings, "airgap_mode", False)
    monkeypatch.setattr(settings, "mock_local_gpu_down", False)
    monkeypatch.setattr(settings, "local_llm_base_url", "")
    monkeypatch.setattr(settings, "cloud_llm_base_url", "")
    monkeypatch.setattr(settings, "cloud_llm_api_key", "")
    monkeypatch.setattr(settings, "cloud_llm_model", "qwen-plus")


@pytest_asyncio.fixture(autouse=True)
async def clean_billing_state():
    """前后双清：预算配置 / Redis 计量与预警锁 / 预警站内通知。"""
    async def _purge() -> None:
        async with SessionLocal() as db:
            await db.execute(
                delete(InAppNotification).where(
                    InAppNotification.category == "budget_alert", InAppNotification.ref_id == DEPT_A_RD
                )
            )
            await db.execute(
                delete(DeptBudget).where(DeptBudget.dept_id == DEPT_A_RD, DeptBudget.month == MONTH)
            )
            await db.commit()
        await billing.clear_month_metering(DEPT_A_RD, MONTH)

    await _purge()
    yield
    await _purge()


async def _chat(client: httpx.AsyncClient, token: str, agent_id) -> httpx.Response:
    return await client.post(
        f"/api/v1/agents/{agent_id}/chat/stream",
        headers=auth(token),
        json={"query": "出差住宿标准是多少？"},
    )


async def _spend_micro() -> int:
    r = get_redis()
    assert r is not None, "本用例要求 Redis 可用"
    raw = await r.get(billing.spend_key(DEPT_A_RD, MONTH))
    return int(raw) if raw else 0


async def _seed_spend(micro: int) -> None:
    """直接种入 Redis 当月已消耗微元，构造确定性的预算使用率场景。"""
    r = get_redis()
    assert r is not None, "本用例要求 Redis 可用"
    await r.set(billing.spend_key(DEPT_A_RD, MONTH), str(micro), ex=billing.SPEND_TTL_SEC)


async def _budget_alert_count() -> int:
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(InAppNotification).where(
                    InAppNotification.category == "budget_alert",
                    InAppNotification.ref_id == DEPT_A_RD,
                )
            )
        ).scalars().all()
        return len(rows)


async def _set_budget(
    client: httpx.AsyncClient, admin: str, limit_cny: float, *, hard_block: bool
) -> httpx.Response:
    return await client.put(
        "/api/v1/admin/billing/budgets",
        headers=auth(admin),
        json={
            "dept_id": str(DEPT_A_RD),
            "month": MONTH,
            "budget_limit_cny": limit_cny,
            "alert_threshold_pct": 80,
            "is_hard_block": hard_block,
        },
    )


async def test_1_llm_call_metered_into_audit_and_redis(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")

    resp = await _chat(client, dev, agent["id"])
    assert resp.status_code == 200, resp.text
    events = parse_sse(resp.text)
    assert any(e.get("type") == "done" for e in events), events

    async with SessionLocal() as db:
        log = (
            await db.execute(
                select(AuditLog)
                .where(
                    AuditLog.dept_id == DEPT_A_RD,
                    AuditLog.action_type == "llm_call",
                    AuditLog.status == "ok",
                )
                .order_by(AuditLog.id.desc())
                .limit(1)
            )
        ).scalar_one()
        assert log.prompt_tokens > 0
        assert log.completion_tokens > 0
        assert log.total_tokens == log.prompt_tokens + log.completion_tokens
        assert log.model_name == "qwen-plus"
        assert float(log.estimated_cost_cny) > 0
        cost_cny = float(log.estimated_cost_cny)

    spend = await _spend_micro()
    assert spend > 0, "Redis 部门当月消耗必须同步累加"
    assert abs(spend - round(cost_cny * billing.MICRO_PER_CNY)) <= 1


async def test_2_alert_once_at_threshold_and_no_duplicate(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    admin = await login(client, "admin_hq", "Admin@123")
    agent = await find_agent(client, dev, "制度问答助手")

    # 种入已消耗 800 元，预算 1000 元 → 本次调用累加后使用率 >= 80%，触发预警
    await _seed_spend(800 * billing.MICRO_PER_CNY)
    resp = await _set_budget(client, admin, 1000.0, hard_block=False)
    assert resp.status_code == 200, resp.text
    assert await _budget_alert_count() == 0, "配置预算本身不应触发预警"

    resp = await _chat(client, dev, agent["id"])
    assert resp.status_code == 200, resp.text
    assert await _budget_alert_count() == 1, "使用率首次达到 80% 必须发一次站内预警"

    resp = await _chat(client, dev, agent["id"])
    assert resp.status_code == 200, resp.text
    assert await _budget_alert_count() == 1, "同一自然月预警必须去重，不得重复发送"

    async with SessionLocal() as db:
        notice = (
            await db.execute(
                select(InAppNotification).where(InAppNotification.category == "budget_alert")
            )
        ).scalars().first()
        assert notice.recipient_id == ADMIN_ID
        assert "预算预警" in notice.title


async def test_3_hard_block_returns_429_budget_exceeded(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    admin = await login(client, "admin_hq", "Admin@123")
    agent = await find_agent(client, dev, "制度问答助手")

    # 已消耗 1000 元 >= 预算 1000 元（100%）且硬拦截开启
    await _seed_spend(1000 * billing.MICRO_PER_CNY)
    resp = await _set_budget(client, admin, 1000.0, hard_block=True)
    assert resp.status_code == 200, resp.text

    resp = await _chat(client, dev, agent["id"])
    assert resp.status_code == 429, resp.text
    assert resp.json()["code"] == "BUDGET_EXCEEDED"
    assert "预算已用尽" in resp.json()["message"]

    async with SessionLocal() as db:
        blocked = (
            await db.execute(
                select(AuditLog)
                .where(AuditLog.dept_id == DEPT_A_RD, AuditLog.status == "blocked_budget")
                .order_by(AuditLog.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        assert blocked is not None, "硬拦截必须落一条拦截审计记录"


async def test_4_raise_budget_restores_calls(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    admin = await login(client, "admin_hq", "Admin@123")
    agent = await find_agent(client, dev, "制度问答助手")

    await _seed_spend(1000 * billing.MICRO_PER_CNY)
    resp = await _set_budget(client, admin, 1000.0, hard_block=True)
    assert resp.status_code == 200, resp.text
    resp = await _chat(client, dev, agent["id"])
    assert resp.status_code == 429, "预算未调整前应维持硬拦截"

    # 管理员调高预算 → 缓存立即失效，同部门恢复正常调用
    resp = await _set_budget(client, admin, 100000.0, hard_block=True)
    assert resp.status_code == 200, resp.text

    resp = await _chat(client, dev, agent["id"])
    assert resp.status_code == 200, resp.text
    events = parse_sse(resp.text)
    assert any(e.get("type") == "done" for e in events)


async def test_5_csv_export_with_bom_and_chinese_headers(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    resp = await client.get(
        f"/api/v1/admin/billing/export.csv?month={MONTH}", headers=auth(admin)
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert resp.text.startswith("\ufeff"), "CSV 必须带 UTF-8 BOM 保证 Excel 中文不乱码"
    for col in ["月份", "子公司", "部门", "调用次数", "输入Token", "输出Token", "总Token", "估算费用(元)", "月度预算(元)", "预算使用率"]:
        assert col in resp.text, f"缺少列头：{col}"
    assert "子公司A-研发工艺部" in resp.text


async def test_6_billing_admin_api_rbac(client: httpx.AsyncClient):
    fin = await login(client, "fin_subb", "Fin@123")
    resp = await client.get(
        f"/api/v1/admin/billing/summary?month={MONTH}", headers=auth(fin)
    )
    assert resp.status_code == 403, "普通员工不得访问计费看板"

    auditor = await login(client, "auditor_hq", "Audit@123")
    resp = await client.get(
        f"/api/v1/admin/billing/summary?month={MONTH}", headers=auth(auditor)
    )
    assert resp.status_code == 200, "审计员应可只读访问计费看板"

    resp = await client.put(
        "/api/v1/admin/billing/budgets",
        headers=auth(auditor),
        json={
            "dept_id": str(DEPT_A_RD),
            "month": MONTH,
            "budget_limit_cny": 1.0,
        },
    )
    assert resp.status_code == 403, "审计员为只读视角，禁止修改预算"

    dev = await login(client, "dev_suba", "Dev@123")
    resp = await client.put(
        "/api/v1/admin/billing/pricing/qwen-plus",
        headers=auth(dev),
        json={"input_price_per_1k": 1, "output_price_per_1k": 1},
    )
    assert resp.status_code == 403, "开发者不得修改模型单价"


async def test_7_summary_and_budgets_readme(client: httpx.AsyncClient):
    """看板聚合口径冒烟：KPI 字段、部门行、模型排行与预算列表齐全。"""
    dev = await login(client, "dev_suba", "Dev@123")
    admin = await login(client, "admin_hq", "Admin@123")
    agent = await find_agent(client, dev, "制度问答助手")
    resp = await _chat(client, dev, agent["id"])  # 确保当月有计量数据
    assert resp.status_code == 200

    resp = await _set_budget(client, admin, 5000.0, hard_block=False)
    assert resp.status_code == 200

    s = (
        await client.get(f"/api/v1/admin/billing/summary?month={MONTH}", headers=auth(admin))
    ).json()["data"]
    assert s["month"] == MONTH
    assert s["total_calls"] > 0
    assert s["total_tokens"] > 0
    assert s["estimated_cost_cny"] > 0
    assert 0 <= s["local_free_ratio"] <= 1
    dept_row = next(d for d in s["departments"] if d["dept_name"] == "子公司A-研发工艺部")
    assert dept_row["calls"] > 0 and dept_row["total_tokens"] > 0
    assert any(m["model_name"] == "qwen-plus" for m in s["models"])
    assert isinstance(s["daily_trend"], list) and s["daily_trend"]

    budgets = (
        await client.get(f"/api/v1/admin/billing/budgets?month={MONTH}", headers=auth(admin))
    ).json()["data"]
    row = next(b for b in budgets if uuid.UUID(b["dept_id"]) == DEPT_A_RD)
    assert row["budget_limit_cny"] == 5000.0 and row["is_hard_block"] is False
