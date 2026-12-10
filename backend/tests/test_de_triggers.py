"""数字员工三种触发方式验收：手动派单 / APScheduler 定时 / Webhook 事件。"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid

import httpx
import pytest
import pytest_asyncio

from app.db.models import AuditLog, DETask, DigitalEmployee
from app.modules.digital_employee.scheduler import (
    _run_scheduled,
    scheduler,
    sync_scheduled_jobs,
)
from app.core.database import SessionLocal
from tests.conftest import auth, find_agent, login

PREFIX = "E2E-触发"


@pytest_asyncio.fixture(autouse=True)
async def cleanup_de():
    yield
    from sqlalchemy import delete

    async with SessionLocal() as db:
        rows = (
            await db.execute(
                DigitalEmployee.__table__.select().where(
                    DigitalEmployee.role_name.startswith(PREFIX)
                )
            )
        ).fetchall()
        if rows:
            ids = [r.id for r in rows]
            # 先删关联任务（外键约束），再删岗位本体
            await db.execute(DETask.__table__.delete().where(DETask.de_id.in_(ids)))
            await db.execute(
                delete(DigitalEmployee).where(DigitalEmployee.id.in_(ids))
            )
            await db.commit()
        # 同步移除调度器中的遗留 job
        await sync_scheduled_jobs(db)


async def _create_de(
    client: httpx.AsyncClient, token: str, trigger_config: dict, name_suffix: str = ""
) -> dict:
    agent = await find_agent(client, token, "合同")
    resp = await client.post(
        "/api/v1/de",
        headers=auth(token),
        json={
            "role_name": f"{PREFIX}{name_suffix}-{uuid.uuid4().hex[:6]}",
            "agent_id": agent["id"],
            "trigger_config": trigger_config,
        },
    )
    return resp


# ---------------------------------------------------------------- 用例 1：Cron 校验
async def test_1_invalid_cron_rejected(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    resp = await _create_de(
        client, admin, {"type": "cron", "cron": "99 * * *"}, "非法cron"
    )
    assert resp.status_code == 400, resp.text
    assert "Cron" in resp.json()["message"]

    resp = await _create_de(client, admin, {"type": "rocket"}, "非法类型")
    assert resp.status_code == 400

    resp = await _create_de(client, admin, {"type": "cron", "cron": "0 8 * * *"}, "合法cron")
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["trigger_config"]["cron"] == "0 8 * * *"


# ---------------------------------------------------------------- 用例 2：定时触发
async def test_2_scheduled_dispatch(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    created = (
        await _create_de(
            client,
            admin,
            {
                "type": "cron",
                "cron": "0 8 * * *",
                "input_payload": {
                    "contract_no": "CRON-DAILY-001",
                    "contract_text": "例行巡检：条款结构完整，未发现重大风险点。",
                },
            },
            "定时",
        )
    ).json()["data"]
    de_id = created["id"]

    # 调度器同步后应注册对应 job
    count = await sync_scheduled_jobs()
    assert count >= 1
    assert any(j.id == f"de-cron-{de_id}" for j in scheduler.get_jobs())

    # 直接执行定时回调（不真等 cron 到点）
    await _run_scheduled(de_id)

    tasks = (await client.get("/api/v1/de/tasks", headers=auth(admin))).json()["data"]
    task = next(
        t
        for t in tasks
        if t["trigger_source"] == "schedule"
        and t["input_payload"].get("contract_no") == "CRON-DAILY-001"
    )
    assert task["status"] == "completed"  # 低风险自动放行

    # 定时触发审计落库（系统触发，无登录用户）
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                AuditLog.__table__.select().where(
                    AuditLog.action_type == "de_task_dispatch",
                    AuditLog.target_id == task["id"],
                )
            )
        ).fetchall()
        assert rows, "定时派发必须写审计"
        assert rows[-1].user_id is None  # 系统触发无登录用户


# ---------------------------------------------------------------- 用例 3：Webhook 验签
async def test_3_webhook_signature(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    created = (
        await _create_de(client, admin, {"type": "webhook"}, "事件")
    ).json()["data"]
    de_id = created["id"]
    assert created["trigger_config"].get("webhook_secret") is None  # 响应不得回传明文密钥

    # owner 查看密钥
    info = (
        await client.get(f"/api/v1/de/{de_id}/webhook-info", headers=auth(admin))
    ).json()["data"]
    secret = info["secret"]
    assert secret and "/api/v1/de/webhook/" in info["url"]

    body = json.dumps(
        {
            "contract_no": "HT-WEBHOOK-001",
            "contract_text": "外部系统新上传合同，含高额违约金条款，属高风险。",
        }
    ).encode()

    # 3.1 无签名 → 401
    resp = await client.post(f"/api/v1/de/webhook/{de_id}", content=body)
    assert resp.status_code == 401

    # 3.2 错误签名 → 401 + 拒绝审计
    resp = await client.post(
        f"/api/v1/de/webhook/{de_id}",
        content=body,
        headers={"X-Signature": "sha256=" + "0" * 64},
    )
    assert resp.status_code == 401
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                AuditLog.__table__.select().where(
                    AuditLog.action_type == "de_webhook_rejected",
                    AuditLog.target_id == de_id,
                )
            )
        ).fetchall()
        assert rows, "验签失败必须写拒绝审计"

    # 3.3 正确签名 → 200 + 任务 trigger_source=webhook + 高风险挂起进入站内待办
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    resp = await client.post(
        f"/api/v1/de/webhook/{de_id}",
        content=body,
        headers={"X-Signature": sig},
    )
    assert resp.status_code == 200, resp.text
    task = resp.json()["data"]
    assert task["status"] == "waiting_human"
    assert task["interrupt_payload"]["risk_level"] == "high"

    tasks = (await client.get("/api/v1/de/tasks", headers=auth(admin))).json()["data"]
    persisted = next(t for t in tasks if t["id"] == task["id"])
    assert persisted["trigger_source"] == "webhook"

    # 3.4 非 webhook 类型的 DE 调用 → 404（不暴露端点）
    manual_des = [
        d
        for d in (await client.get("/api/v1/de", headers=auth(admin))).json()["data"]
        if d["trigger_config"].get("type") in (None, "manual") and "合同" in d["role_name"]
    ]
    if manual_des:
        resp = await client.post(
            f"/api/v1/de/webhook/{manual_des[0]['id']}", content=b"{}"
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------- 用例 4：调度器对账
async def test_4_scheduler_reconciliation(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    created = (
        await _create_de(client, admin, {"type": "cron", "cron": "*/30 * * * *"}, "对账")
    ).json()["data"]
    await sync_scheduled_jobs()
    assert any(j.id == f"de-cron-{created['id']}" for j in scheduler.get_jobs())

    # 删除该 DE 后重新对账，job 应被移除（模拟清理路径）
    async with SessionLocal() as db:
        obj = await db.get(DigitalEmployee, uuid.UUID(created["id"]))
        if obj and obj.role_name.startswith(PREFIX):
            await db.delete(obj)
            await db.commit()
    await sync_scheduled_jobs()
    assert not any(j.id == f"de-cron-{created['id']}" for j in scheduler.get_jobs())


# ---------------------------------------------------------------- 用例 5：手动派单回归
async def test_5_manual_dispatch_regression(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    created = (
        await _create_de(client, admin, {"type": "manual"}, "手动")
    ).json()["data"]
    resp = await client.post(
        "/api/v1/de/tasks",
        headers=auth(admin),
        json={
            "de_id": created["id"],
            "input_payload": {
                "contract_no": "HT-MANUAL-001",
                "contract_text": "条款结构完整，无重大风险。",
            },
        },
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == "completed"
