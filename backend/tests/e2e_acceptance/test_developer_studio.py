from __future__ import annotations

import httpx

from app.modules.agent_engine.templates import deep_agent_dsl, workflow_dsl
from tests.conftest import auth, find_agent, login, parse_sse
from tests.e2e_acceptance.helpers import create_agent, e2e_name, policy_kb_id

SANDBOX = "http://127.0.0.1:8100"


async def _chat(client: httpx.AsyncClient, token: str, agent_id: str, query: str, dsl: dict):
    resp = await client.post(
        f"/api/v1/agents/{agent_id}/chat/stream",
        headers=auth(token),
        json={"query": query, "dsl": dsl},
    )
    return resp, parse_sse(resp.text)


async def test_d01_nine_node_workflow_both_branches(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")
    kb_id = await policy_kb_id(client, dev)

    dsl = {
        "dsl_version": "3.0",
        "mode": "workflow",
        "variables": [],
        "nodes": [
            {"id": "start", "type": "start", "position": {"x": 20, "y": 200},
             "config": {"inputs": [{"name": "query", "type": "string", "required": True}]}},
            {"id": "kb_1", "type": "kb_retrieve", "position": {"x": 160, "y": 200},
             "config": {"kb_ids": [kb_id], "top_k": 5, "score_threshold": 0.14,
                        "strict_no_hallucination": True, "query_template": "{{start.query}}"}},
            {"id": "cond_1", "type": "condition", "position": {"x": 300, "y": 200},
             "config": {"branches": [
                 {"branch_id": "valid", "expression": "kb_1.hit_status == 'valid'"},
                 {"branch_id": "default", "expression": "default"},
             ]}},
            {"id": "assign_1", "type": "assign", "position": {"x": 440, "y": 120},
             "config": {"assignments": {"branch": "hit"}}},
            {"id": "code_1", "type": "code_python", "position": {"x": 580, "y": 120},
             "config": {"timeout_sec": 3, "inputs": {},
                        "code": "def main(inputs):\n    return {'sum': 2 + 3}"}},
            {"id": "llm_1", "type": "llm", "position": {"x": 720, "y": 120},
             "config": {"model_tier": "auto_route", "temperature": 0.2,
                        "system_prompt": "仅依据检索片段作答",
                        "user_prompt": "问题：{{start.query}}\n片段：{{kb_1.chunks}}"}},
            {"id": "reply_hit", "type": "reply", "position": {"x": 860, "y": 120},
             "config": {"content_template": "{{llm_1.text}}", "attach_citations_from": "kb_1"}},
            {"id": "reply_miss", "type": "reply", "position": {"x": 440, "y": 300},
             "config": {"content_template": "未在您有权查阅的有效知识库中找到相关条款。",
                        "record_knowledge_gap": False}},
            {"id": "end", "type": "end", "position": {"x": 1000, "y": 200}, "config": {}},
        ],
        "edges": [
            {"source": "start", "target": "kb_1"},
            {"source": "kb_1", "target": "cond_1"},
            {"source": "cond_1", "sourceHandle": "valid", "target": "assign_1"},
            {"source": "assign_1", "target": "code_1"},
            {"source": "code_1", "target": "llm_1"},
            {"source": "llm_1", "target": "reply_hit"},
            {"source": "reply_hit", "target": "end"},
            {"source": "cond_1", "sourceHandle": "default", "target": "reply_miss"},
            {"source": "reply_miss", "target": "end"},
        ],
    }
    assert len(dsl["nodes"]) == 9

    hit_resp, hit_events = await _chat(
        client, dev, agent["id"], "出差住宿标准是多少？", dsl
    )
    assert hit_resp.status_code == 200, hit_resp.text
    hit_nodes = [e["node"] for e in hit_events if e["type"] == "node_start"]
    assert {"start", "kb_1", "cond_1", "assign_1", "code_1", "llm_1", "reply_hit", "end"} <= set(hit_nodes)
    code_trace = next(
        e for e in hit_events if e["type"] == "trace" and e.get("node") == "code_1"
    )
    assert code_trace["detail"]["result"] == {"sum": 5}
    hit_done = next(e for e in hit_events if e["type"] == "done")
    assert hit_done["citations"] and "住宿" in hit_done["reply"]

    miss_resp, miss_events = await _chat(
        client, dev, agent["id"], "E2E-D01 量子纠缠实验室的采购审批流程是什么？", dsl
    )
    assert miss_resp.status_code == 200
    miss_nodes = [e["node"] for e in miss_events if e["type"] == "node_start"]
    assert "reply_miss" in miss_nodes
    miss_done = next(e for e in miss_events if e["type"] == "done")
    assert not miss_done["citations"]
    assert "未在" in miss_done["reply"]


async def test_d02_sandbox_blocks_network_and_file_access(client: httpx.AsyncClient):
    health = httpx.get(f"{SANDBOX}/health", timeout=5)
    assert health.status_code == 200 and health.json()["ok"] is True

    network = httpx.post(
        f"{SANDBOX}/execute",
        json={
            "code": "import urllib.request\ndef main(inputs):\n    return urllib.request.urlopen('http://example.com').status\n",
            "inputs": {},
            "timeout_sec": 3,
        },
        timeout=10,
    ).json()
    assert network["ok"] is False and "禁止导入模块" in network["error"]

    file_read = httpx.post(
        f"{SANDBOX}/execute",
        json={
            "code": "def main(inputs):\n    return open('/etc/passwd').read()\n",
            "inputs": {},
            "timeout_sec": 3,
        },
        timeout=10,
    ).json()
    assert file_read["ok"] is False
    assert "open" in file_read["error"] or "禁止" in file_read["error"]

    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")
    dsl = {
        "dsl_version": "3.0",
        "mode": "workflow",
        "nodes": [
            {"id": "start", "type": "start", "position": {"x": 0, "y": 0}, "config": {}},
            {"id": "code_1", "type": "code_python", "position": {"x": 200, "y": 0},
             "config": {"timeout_sec": 3, "inputs": {},
                        "code": "import urllib.request\ndef main(inputs):\n    return {}\n"}},
            {"id": "reply_1", "type": "reply", "position": {"x": 400, "y": 0},
             "config": {"content_template": "ok"}},
        ],
        "edges": [
            {"source": "start", "target": "code_1"},
            {"source": "code_1", "target": "reply_1"},
        ],
    }
    resp, events = await _chat(client, dev, agent["id"], "E2E-D02 触发联网代码", dsl)
    assert resp.status_code == 200
    assert any(
        e["type"] == "error" and "禁止导入模块" in e.get("message", "") for e in events
    )

    main_health = await client.get("/health")
    assert main_health.status_code == 200
    assert main_health.json()["data"]["status"] == "up"


async def test_d03_deep_agent_respects_max_steps(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")
    dsl = {**deep_agent_dsl([]), "max_steps": 2}

    resp, events = await _chat(client, dev, agent["id"], "E2E-D03 火星基地氧气循环方案", dsl)
    assert resp.status_code == 200, resp.text
    plan = next(
        e for e in events if e["type"] == "trace" and e.get("node") == "plan"
    )
    assert len(plan["detail"]["plan"]) >= 3

    acts = [e for e in events if e["type"] == "trace" and e.get("node") == "act"]
    steps = [e["detail"]["step"] for e in acts]
    assert steps == [1, 2], f"应在 max_steps=2 内停止，实际 {steps}"
    done = next(e for e in events if e["type"] == "done")
    assert done["reply"]


async def test_d04_market_submit_rejected_before_sample_trial(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await create_agent(
        client, dev, e2e_name("D04-未试跑智能体"), workflow_dsl([]), publish=False
    )

    submit = await client.post(
        "/api/v1/market/items",
        headers=auth(dev),
        json={
            "item_type": "app",
            "ref_id": agent["id"],
            "title": e2e_name("D04-上架申请"),
            "summary": "未完成示例试跑，应被拦截",
            "visibility": "dept",
            "version": "1.0.0",
        },
    )
    assert submit.status_code == 400, submit.text
    assert "示例试跑未通过" in submit.json()["message"]
