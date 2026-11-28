from __future__ import annotations

import json

import httpx

import app.adapters.llm.client as llm_client
from app.core.config import settings
from app.core.pii_masker import mask_text
from tests.conftest import auth, find_agent, login, parse_sse


async def _chat(client: httpx.AsyncClient, token: str, agent_id: str, query: str, dsl: dict | None = None):
    body: dict = {"query": query}
    if dsl:
        body["dsl"] = dsl
    resp = await client.post(f"/api/v1/agents/{agent_id}/chat/stream", headers=auth(token), json=body)
    return resp, parse_sse(resp.text)


async def test_cross_subsidiary_confidential_returns_empty_not_403(client: httpx.AsyncClient):
    fin = await login(client, "fin_subb", "Fin@123")
    agent = await find_agent(client, fin, "精密工艺问答")

    resp, events = await _chat(client, fin, agent["id"], "RV-3200 装配扭矩要求是多少？")
    assert resp.status_code == 200, resp.text
    done = next(e for e in events if e["type"] == "done")
    assert "未在" in done["reply"] or "未找到" in done["reply"]
    assert not done["citations"]
    assert not any(e["type"] == "citation" for e in events)
    assert resp.status_code != 403

    docs = (await client.get("/api/v1/kb/documents", headers=auth(fin))).json()["data"]
    assert all(d["classification"] != "confidential" for d in docs)


async def test_local_gpu_down_fail_closed_503_and_zero_cloud_calls(
    client: httpx.AsyncClient, monkeypatch
):
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")
    monkeypatch.setattr(settings, "mock_local_gpu_down", True)
    llm_client.reset_counters()

    resp = await client.post(
        f"/api/v1/agents/{agent['id']}/chat/stream",
        headers=auth(dev),
        json={"query": "RV-3200-2026-A01 的装配扭矩要求是多少？"},
    )
    assert resp.status_code == 503, resp.text
    assert resp.json()["code"] == 503
    assert llm_client.cloud_call_count == 0
    assert llm_client.local_call_count == 0


async def test_pii_masked_before_cloud_and_in_audit_logs(client: httpx.AsyncClient):
    raw_phone = "13800138000"
    raw_email = "finance@lingshu.com"
    masked = mask_text(f"电话 {raw_phone}，邮箱 {raw_email}，客户编号 KH-2026-001")
    assert raw_phone not in masked
    assert raw_email not in masked
    assert "KH-2026-001" not in masked

    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")
    resp, events = await _chat(client, dev, agent["id"], "公司财务咨询电话和邮箱是多少？")
    assert resp.status_code == 200
    done = next(e for e in events if e["type"] == "done")
    assert done["route"] == "cloud_api"

    admin = await login(client, "admin_hq", "Admin@123")
    logs = (await client.get("/api/v1/audit/logs?limit=200", headers=auth(admin))).json()["data"]["items"]
    dump = json.dumps(logs, ensure_ascii=False)
    assert raw_phone not in dump
    assert raw_email not in dump
    assert "138****8000" in dump or "f***@lingshu.com" in dump
