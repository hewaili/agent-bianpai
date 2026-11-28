from __future__ import annotations

import json
import uuid

import httpx
import pytest
from sqlalchemy import select

import app.adapters.llm.client as llm_client
from app.core.database import SessionLocal
from app.db.models import KnowledgeGap, Tool
from tests.conftest import auth, find_agent, login, parse_sse
from tests.e2e_acceptance.helpers import (
    delete_document,
    delete_gap,
    delete_task,
    e2e_name,
    upload_markdown,
)


async def _chat(client: httpx.AsyncClient, token: str, agent_id: str, query: str, dsl=None):
    body: dict = {"query": query}
    if dsl is not None:
        body["dsl"] = dsl
    resp = await client.post(
        f"/api/v1/agents/{agent_id}/chat/stream", headers=auth(token), json=body
    )
    return resp, parse_sse(resp.text)


async def test_u02_policy_answer_returns_chunk_version_and_location(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")

    resp, events = await _chat(client, dev, agent["id"], "出差住宿标准是多少？")
    assert resp.status_code == 200, resp.text
    citations = [e for e in events if e["type"] == "citation"]
    assert citations and citations[0]["citations"], "必须返回命中切片引用"

    cite = citations[0]["citations"][0]
    assert cite["doc_title"]
    assert cite["version"], "引用必须带版本号"
    assert isinstance(cite["location"], dict) and cite["location"].get("section"), "引用必须带定位元数据"
    assert cite["score"] >= 0.65

    done = next(e for e in events if e["type"] == "done")
    assert done["reply"] and done["citations"]


async def test_u03_confidential_preview_watermark_and_download_403(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    docs = (await client.get("/api/v1/kb/documents", headers=auth(dev))).json()["data"]
    doc = next(d for d in docs if d["classification"] == "confidential" and "减速箱" in d["title"])

    preview = await client.get(f"/api/v1/kb/documents/{doc['id']}/preview", headers=auth(dev))
    assert preview.status_code == 200, preview.text
    data = preview.json()["data"]
    wm = data["watermark"]
    assert {"name", "employee_no", "timestamp", "text"} <= set(wm)
    assert wm["employee_no"] == "SUBA-2048"
    assert data["download_allowed"] is False

    download = await client.get(f"/api/v1/kb/documents/{doc['id']}/download", headers=auth(dev))
    assert download.status_code == 403, download.text
    assert download.json()["code"] == 403


async def test_u04_cross_subsidiary_search_empty_200_and_gap(client: httpx.AsyncClient):
    fin = await login(client, "fin_subb", "Fin@123")
    me = (await client.get("/api/v1/auth/me", headers=auth(fin))).json()["data"]
    query = "E2E-U04 RV-3200 装配扭矩要求是多少？"

    resp = await client.post("/api/v1/kb/search", headers=auth(fin), json={"query": query})
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["hit_status"] == "miss"
    assert data["chunks"] == []
    assert data["citations"] == []
    assert not any("减速箱" in c["doc_title"] for c in data["chunks"])

    async with SessionLocal() as db:
        gaps = (
            await db.execute(
                select(KnowledgeGap).where(
                    KnowledgeGap.query_text == query,
                    KnowledgeGap.asked_by == uuid.UUID(me["id"]),
                )
            )
        ).scalars().all()
        assert gaps, "越权空结果必须写入知识缺口"
        gap_id = str(gaps[-1].id)
    await delete_gap(gap_id)


async def test_u05_deprecated_document_strict_reject_and_gap(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    kbs = (await client.get("/api/v1/kb/knowledge-bases", headers=auth(dev))).json()["data"]
    kb_id = next(k["id"] for k in kbs if k["name"] == "集团制度库")
    title = e2e_name("U05-废止文档")
    content = (
        f"# {title}\n\n## 采购审批\n\n"
        "量子纠缠实验室的采购审批流程包括立项、审批与验收三个环节。\n"
    )
    doc = await upload_markdown(client, dev, kb_id, title, content, "public")
    try:
        patch = await client.patch(
            f"/api/v1/kb/documents/{doc['id']}/status",
            headers=auth(dev),
            json={"status": "deprecated"},
        )
        assert patch.status_code == 200, patch.text

        query = "E2E-U05 量子纠缠实验室的采购审批流程是什么？"
        resp = await client.post(
            "/api/v1/kb/search",
            headers=auth(dev),
            json={"query": query, "kb_ids": [kb_id]},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["hit_status"] == "miss"
        assert data["reason"] == "deprecated_only"
        assert data["chunks"] == []

        async with SessionLocal() as db:
            gaps = (
                await db.execute(
                    select(KnowledgeGap).where(KnowledgeGap.query_text == query)
                )
            ).scalars().all()
            assert gaps, "废止命中必须触发严格拒答并写知识缺口"
            gap_id = str(gaps[-1].id)
        await delete_gap(gap_id)
    finally:
        await delete_document(doc["id"])


async def test_u06_cloud_pii_masked_in_mock_and_audit(client: httpx.AsyncClient):
    raw_phone = "13800138000"
    raw_email = "finance@lingshu.com"
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")
    kbs = (await client.get("/api/v1/kb/knowledge-bases", headers=auth(dev))).json()["data"]
    policy_kb = next(k["id"] for k in kbs if k["name"] == "集团制度库")
    # 使用仅挂载公开库的 DSL 覆盖，避免智能体后续被人工追加机密库导致强制本地
    dsl = {
        "dsl_version": "3.0",
        "mode": "workflow",
        "variables": [],
        "nodes": [
            {"id": "start", "type": "start", "position": {"x": 20, "y": 160},
             "config": {"inputs": [{"name": "query", "type": "string", "required": True}]}},
            {"id": "kb_1", "type": "kb_retrieve", "position": {"x": 180, "y": 160},
             "config": {"kb_ids": [policy_kb], "top_k": 5, "score_threshold": 0.14,
                        "strict_no_hallucination": True, "query_template": "{{start.query}}"}},
            {"id": "llm_1", "type": "llm", "position": {"x": 360, "y": 160},
             "config": {"model_id": "auto_route", "temperature": 0.2,
                        "system_prompt": "仅依据检索片段作答",
                        "user_prompt": "问题：{{start.query}}\n片段：{{kb_1.chunks}}"}},
            {"id": "reply_1", "type": "reply", "position": {"x": 540, "y": 160},
             "config": {"content_template": "{{llm_1.text}}", "attach_citations_from": "kb_1"}},
            {"id": "end", "type": "end", "position": {"x": 720, "y": 160}, "config": {}},
        ],
        "edges": [
            {"source": "start", "target": "kb_1"},
            {"source": "kb_1", "target": "llm_1"},
            {"source": "llm_1", "target": "reply_1"},
            {"source": "reply_1", "target": "end"},
        ],
    }
    llm_client.reset_counters()

    resp, events = await _chat(
        client, dev, agent["id"], "公司财务咨询电话和邮箱是多少？", dsl
    )
    assert resp.status_code == 200, resp.text
    done = next(e for e in events if e["type"] == "done")
    assert done["route"] == "cloud_api"

    cloud_dump = json.dumps(llm_client.last_cloud_messages, ensure_ascii=False)
    assert raw_phone not in cloud_dump and raw_email not in cloud_dump
    assert "138****8000" in cloud_dump
    assert "f***@lingshu.com" in cloud_dump

    admin = await login(client, "admin_hq", "Admin@123")
    logs = (await client.get("/api/v1/audit/logs?limit=300", headers=auth(admin))).json()["data"]["items"]
    audit_dump = json.dumps(logs, ensure_ascii=False)
    assert raw_phone not in audit_dump and raw_email not in audit_dump


async def test_u07_tool_double_auth_isolates_subsidiary_and_hides_secret(client: httpx.AsyncClient):
    fin = await login(client, "fin_subb", "Fin@123")
    tools = (await client.get("/api/v1/tools", headers=auth(fin))).json()["data"]
    erp = next(t for t in tools if "ERP" in t["name"])

    resp = await client.post(
        f"/api/v1/tools/{erp['id']}/test", headers=auth(fin), json={"params": {}}
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()["data"]
    assert {row["subsidiary"] for row in payload["result"]} == {
        "10000000-0000-0000-0000-000000000003"
    }
    assert payload["credential_status"].startswith("已托管")
    dump = json.dumps(payload, ensure_ascii=False)
    assert "erp-prod-api-key-lingshu-2026" not in dump

    async with SessionLocal() as db:
        tool = await db.get(Tool, uuid.UUID(erp["id"]))
        assert tool and tool.encrypted_credentials
        assert "erp-prod-api-key-lingshu-2026" not in tool.encrypted_credentials


async def test_u08_de_high_risk_interrupt_and_resume_from_checkpoint(client: httpx.AsyncClient):
    health = (await client.get("/health")).json()["data"]
    assert health["checkpointer"] == "postgres"

    admin = await login(client, "admin_hq", "Admin@123")
    des = (await client.get("/api/v1/de", headers=auth(admin))).json()["data"]
    de = next(d for d in des if "合同" in d["role_name"])
    contract_no = e2e_name("U08-HT")

    created = await client.post(
        "/api/v1/de/tasks",
        headers=auth(admin),
        json={
            "de_id": de["id"],
            "input_payload": {
                "contract_no": contract_no,
                "contract_text": "本合同含高额违约金与预付条款，属于高风险合同。",
            },
        },
    )
    assert created.status_code == 200, created.text
    task = created.json()["data"]
    assert task["status"] == "waiting_human"
    assert task["checkpointer"] == "postgres"

    try:
        legal = await login(client, "legal_hq", "Legal@123")
        resumed = await client.post(
            f"/api/v1/de/tasks/{task['id']}/resume",
            headers=auth(legal),
            json={"decision": "approved", "comment": "E2E 同意放行"},
        )
        assert resumed.status_code == 200, resumed.text
        data = resumed.json()["data"]
        assert data["status"] == "completed"
        output = data["output_result"]
        assert output["status"] == "completed"
        assert output["human_decision"]["comment"] == "E2E 同意放行"
    finally:
        await delete_task(task["id"])
