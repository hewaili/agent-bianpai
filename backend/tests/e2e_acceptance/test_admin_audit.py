from __future__ import annotations

import json
import re
import uuid

import httpx
import pytest
from sqlalchemy import select, text

import app.adapters.llm.client as llm_client
from app.core.config import settings
from app.core.database import SessionLocal
from app.db.models import AirgapPackage, AuditLog
from app.modules.agent_engine.templates import workflow_dsl
from tests.conftest import auth, find_agent, login, parse_sse
from tests.e2e_acceptance.helpers import create_agent, e2e_name, policy_kb_id


async def test_a01_disable_employee_revokes_old_jwt(client: httpx.AsyncClient, temp_user):
    user, token = temp_user
    assert (await client.get("/api/v1/auth/me", headers=auth(token))).status_code == 200

    admin = await login(client, "admin_hq", "Admin@123")
    disabled = await client.post(
        f"/api/v1/admin/users/{user.id}/disable", headers=auth(admin)
    )
    assert disabled.status_code == 200, disabled.text

    old = await client.get("/api/v1/auth/me", headers=auth(token))
    assert old.status_code == 401, old.text
    assert old.json()["code"] == 401


async def test_a02_fail_closed_503_zero_cloud_and_audit(client: httpx.AsyncClient, monkeypatch):
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")
    monkeypatch.setattr(settings, "mock_local_gpu_down", True)
    llm_client.reset_counters()

    resp = await client.post(
        f"/api/v1/agents/{agent['id']}/chat/stream",
        headers=auth(dev),
        json={"query": "E2E-A02 RV-3200-2026-A01 的装配扭矩要求是多少？"},
    )
    assert resp.status_code == 503, resp.text
    assert resp.json()["code"] == 503
    assert llm_client.cloud_call_count == 0
    assert llm_client.local_call_count == 0

    me = (await client.get("/api/v1/auth/me", headers=auth(dev))).json()["data"]
    async with SessionLocal() as db:
        log = (
            await db.execute(
                select(AuditLog)
                .where(
                    AuditLog.route_target == "blocked_fail_closed",
                    AuditLog.user_id == uuid.UUID(me["id"]),
                )
                .order_by(AuditLog.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        assert log is not None, "Fail-Closed 必须写入审计"
        assert log.status == "error"
        assert log.action_type == "llm_call"
        assert log.masked_request


async def test_a03_market_review_level_single_dept_and_three_tier(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")

    pure = await create_agent(client, admin, e2e_name("A03-纯模板"), workflow_dsl([]))
    pure_submit = await client.post(
        "/api/v1/market/items",
        headers=auth(admin),
        json={
            "item_type": "app",
            "ref_id": pure["id"],
            "title": e2e_name("A03-纯模板上架"),
            "summary": "仅本部门、纯模板",
            "visibility": "dept",
            "version": "1.0.0",
        },
    )
    assert pure_submit.status_code == 200, pure_submit.text
    assert pure_submit.json()["data"]["review_level"] == "single_dept"

    grouped = await create_agent(client, admin, e2e_name("A03-跨部门"), workflow_dsl([]))
    group_submit = await client.post(
        "/api/v1/market/items",
        headers=auth(admin),
        json={
            "item_type": "app",
            "ref_id": grouped["id"],
            "title": e2e_name("A03-跨部门上架"),
            "summary": "跨部门可见",
            "visibility": "group",
            "version": "1.0.0",
        },
    )
    assert group_submit.status_code == 200, group_submit.text
    assert group_submit.json()["data"]["review_level"] == "three_tier"

    code_dsl = {
        "dsl_version": "3.0",
        "mode": "workflow",
        "nodes": [
            {"id": "start", "type": "start", "position": {"x": 0, "y": 0}, "config": {}},
            {"id": "code_1", "type": "code_python", "position": {"x": 200, "y": 0},
             "config": {"timeout_sec": 3, "inputs": {},
                        "code": "def main(inputs):\n    return {'ok': True}"}},
            {"id": "reply_1", "type": "reply", "position": {"x": 400, "y": 0},
             "config": {"content_template": "ok"}},
            {"id": "end", "type": "end", "position": {"x": 600, "y": 0}, "config": {}},
        ],
        "edges": [
            {"source": "start", "target": "code_1"},
            {"source": "code_1", "target": "reply_1"},
            {"source": "reply_1", "target": "end"},
        ],
    }
    coded = await create_agent(client, admin, e2e_name("A03-含代码"), code_dsl)
    code_submit = await client.post(
        "/api/v1/market/items",
        headers=auth(admin),
        json={
            "item_type": "app",
            "ref_id": coded["id"],
            "title": e2e_name("A03-含代码上架"),
            "summary": "含自定义代码节点",
            "visibility": "dept",
            "version": "1.0.0",
        },
    )
    assert code_submit.status_code == 200, code_submit.text
    assert code_submit.json()["data"]["review_level"] == "three_tier"


async def test_a04_airgap_blocks_cloud_and_tampered_package_rejected(
    client: httpx.AsyncClient, monkeypatch
):
    admin = await login(client, "admin_hq", "Admin@123")
    agent = await find_agent(client, admin, "制度问答助手")
    monkeypatch.setattr(settings, "airgap_mode", True)
    llm_client.reset_counters()

    resp = await client.post(
        f"/api/v1/agents/{agent['id']}/chat/stream",
        headers=auth(admin),
        json={"query": "出差住宿标准是多少？"},
    )
    assert resp.status_code == 200, resp.text
    events = parse_sse(resp.text)
    done = next(e for e in events if e["type"] == "done")
    assert done["route"] == "local_vllm", "AIRGAP_MODE 下严禁路由云端"
    assert llm_client.cloud_call_count == 0

    kb_id = await policy_kb_id(client, admin)
    export = await client.post(
        "/api/v1/airgap/export", headers=auth(admin), json={"kb_id": kb_id}
    )
    assert export.status_code == 200, export.text
    package = export.json()["data"]
    checksum = package["sha256_checksum"]

    try:
        download = await client.get(
            f"/api/v1/airgap/packages/{package['id']}/download", headers=auth(admin)
        )
        assert download.status_code == 200
        tampered = bytearray(download.content)
        tampered[-1] ^= 0xFF

        rejected = await client.post(
            "/api/v1/airgap/import",
            headers=auth(admin),
            files={"file": ("E2E-tampered.zls", bytes(tampered), "application/octet-stream")},
            data={"expected_sha256": checksum},
        )
        assert rejected.status_code == 400, rejected.text
        assert "校验失败" in rejected.json()["message"]
    finally:
        async with SessionLocal() as db:
            await db.execute(
                text("DELETE FROM airgap_packages WHERE id = :id"),
                {"id": uuid.UUID(package["id"])},
            )
            await db.commit()


async def test_a05_audit_logs_have_no_pii_or_tool_secret(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    logs = (await client.get("/api/v1/audit/logs?limit=300", headers=auth(admin))).json()["data"]["items"]
    dump = json.dumps(logs, ensure_ascii=False)

    assert not re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", dump), "审计日志不得出现明文手机号"
    assert not re.search(r"(?<!\d)\d{17}[\dXx](?!\d)", dump), "审计日志不得出现明文身份证号"
    assert "finance@lingshu.com" not in dump
    assert "erp-prod-api-key-lingshu-2026" not in dump
    assert "crm-prod-api-key-lingshu-2026" not in dump
    assert settings.jwt_secret_key not in dump

    tools = (await client.get("/api/v1/tools", headers=auth(admin))).json()["data"]
    tools_dump = json.dumps(tools, ensure_ascii=False)
    assert "erp-prod-api-key-lingshu-2026" not in tools_dump
    assert "crm-prod-api-key-lingshu-2026" not in tools_dump


async def test_a06_auditor_write_endpoints_all_forbidden(client: httpx.AsyncClient):
    auditor = await login(client, "auditor_hq", "Audit@123")
    admin = await login(client, "admin_hq", "Admin@123")
    kb_id = await policy_kb_id(client, admin)
    docs = (await client.get("/api/v1/kb/documents", headers=auth(admin))).json()["data"]
    doc = next(d for d in docs if "差旅" in d["title"])

    upload = await client.post(
        "/api/v1/kb/documents",
        headers=auth(auditor),
        files={"file": ("E2E-audit.md", b"# x", "text/markdown")},
        data={"kb_id": kb_id, "title": e2e_name("A06-非法上传"), "classification": "public"},
    )
    assert upload.status_code == 403, upload.text

    disable = await client.post(
        "/api/v1/admin/users/20000000-0000-0000-0000-000000000002/disable",
        headers=auth(auditor),
    )
    assert disable.status_code == 403, disable.text

    status = await client.patch(
        f"/api/v1/kb/documents/{doc['id']}/status",
        headers=auth(auditor),
        json={"status": "deprecated"},
    )
    assert status.status_code == 403, status.text

    export = await client.post(
        "/api/v1/airgap/export", headers=auth(auditor), json={"kb_id": kb_id}
    )
    assert export.status_code == 403, export.text

    review = await client.post(
        f"/api/v1/market/reviews/{uuid.uuid4()}/decision",
        headers=auth(auditor),
        json={"decision": "approved"},
    )
    assert review.status_code == 403, review.text
