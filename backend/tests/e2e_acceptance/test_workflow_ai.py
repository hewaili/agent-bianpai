from __future__ import annotations

import uuid

import httpx

from app.core.config import settings
from app.core.database import SessionLocal
from app.db.models import Workflow
from app.modules.agent_engine.workflow_router import validate_and_fix_dsl
from tests.conftest import auth, login, parse_sse


def test_a09_workflow_dsl_guard_rejects_cycle_and_foreign_kb():
    dsl = {
        "nodes": [
            {"id": "start", "type": "start", "label": "开始", "config": {}},
            {
                "id": "kb_1",
                "type": "kb_retrieve",
                "label": "检索",
                "config": {
                    "kb_ids": ["foreign-kb-id"],
                    "query": {"value_type": "ref", "ref_node_id": "start", "ref_field": "query"},
                },
            },
            {"id": "reply_1", "type": "reply", "label": "回复", "config": {}},
            {"id": "end", "type": "end", "label": "结束", "config": {}},
        ],
        "edges": [
            {"source": "start", "target": "kb_1"},
            {"source": "kb_1", "target": "reply_1"},
            {"source": "reply_1", "target": "kb_1"},  # 制造环路
            {"source": "reply_1", "target": "end"},
        ],
    }
    fixed, errors = validate_and_fix_dsl(dsl, {"allowed-kb-id"}, {"allowed-tool-id"})
    assert any("环路" in e for e in errors), errors
    kb_node = next(n for n in fixed["nodes"] if n["id"] == "kb_1")
    assert "foreign-kb-id" not in kb_node["config"]["kb_ids"], "越权知识库必须被剔除"


async def test_a10_workflow_ai_generate_compiles_and_test_runs(
    client: httpx.AsyncClient, monkeypatch
):
    # 强制走网关 Mock 输出，保证用例确定性与离线可跑
    monkeypatch.setattr(settings, "use_mock_adapters", True)
    monkeypatch.setattr(settings, "local_llm_base_url", "")
    monkeypatch.setattr(settings, "local_llm_api_key", "")
    monkeypatch.setattr(settings, "cloud_llm_base_url", "")
    monkeypatch.setattr(settings, "cloud_llm_api_key", "")

    dev = await login(client, "dev_suba", "Dev@123")
    resp = await client.post(
        "/api/v1/workflows/ai-generate",
        headers=auth(dev),
        json={
            "requirement": "先检索集团制度库，命中有效条款就让大模型审核并回复，没命中就严格拒答并记录知识缺口"
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    workflow_id = data["workflow_id"]
    dsl = data["dsl_json"]
    assert dsl.get("nodes") and dsl.get("edges")
    assert all("position" in n for n in dsl["nodes"]), "所有节点必须自动排版出坐标"

    try:
        run = await client.post(
            f"/api/v1/workflows/{workflow_id}/test-run",
            headers=auth(dev),
            json={"query": "出差住宿标准是多少？"},
        )
        assert run.status_code == 200, run.text
        events = parse_sse(run.text)
        assert any(e.get("type") == "done" for e in events), "试运行必须正常结束"
        assert not any(e.get("type") == "error" for e in events), events
    finally:
        async with SessionLocal() as db:
            wf = await db.get(Workflow, uuid.UUID(workflow_id))
            if wf:
                await db.delete(wf)
                await db.commit()
