from __future__ import annotations

import httpx
import pytest

from app.modules.agent_engine.templates import workflow_dsl
from tests.conftest import auth, find_agent, login, parse_sse

SANDBOX = "http://127.0.0.1:8100"


async def _policy_kb_id(client: httpx.AsyncClient, token: str) -> str:
    kbs = (await client.get("/api/v1/kb/knowledge-bases", headers=auth(token))).json()["data"]
    kb = next(k for k in kbs if k["name"] == "集团制度库")
    return kb["id"]


async def _chat(client: httpx.AsyncClient, token: str, agent_id: str, query: str, dsl: dict):
    resp = await client.post(
        f"/api/v1/agents/{agent_id}/chat/stream",
        headers=auth(token),
        json={"query": query, "dsl": dsl},
    )
    return resp, parse_sse(resp.text)


async def test_dsl_compiles_and_hit_branch(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")
    kb_id = await _policy_kb_id(client, dev)
    dsl = workflow_dsl([kb_id], threshold=0.14)

    resp, events = await _chat(client, dev, agent["id"], "出差住宿标准是多少？", dsl)
    assert resp.status_code == 200, resp.text
    assert any(e["type"] == "citation" for e in events)
    assert any(e["type"] == "node_start" and e.get("node") == "kb_1" for e in events)
    done = next(e for e in events if e["type"] == "done")
    assert "住宿" in done["reply"]
    assert done["citations"], "命中分支必须返回引用"


async def test_dsl_miss_branch_strict_reject(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")
    kb_id = await _policy_kb_id(client, dev)
    dsl = workflow_dsl([kb_id], threshold=0.5)

    resp, events = await _chat(client, dev, agent["id"], "量子纠缠实验室的采购审批流程是什么？", dsl)
    assert resp.status_code == 200
    done = next(e for e in events if e["type"] == "done")
    assert "未在" in done["reply"] or "未找到" in done["reply"]
    assert not done["citations"]


async def test_code_node_runs_in_isolated_sandbox(client: httpx.AsyncClient):
    try:
        health = httpx.get(f"{SANDBOX}/health", timeout=3)
        assert health.json()["ok"] is True
    except httpx.HTTPError:
        pytest.skip("sandbox-runner 未启动，请先运行 uv run uvicorn runner:app --port 8100")

    # 直接校验沙箱拦截联网与文件访问
    blocked = httpx.post(
        f"{SANDBOX}/execute",
        json={"code": "import socket\ndef main(inputs):\n    return {}\n", "inputs": {}, "timeout_sec": 3},
        timeout=10,
    ).json()
    assert blocked["ok"] is False
    assert "禁止导入模块" in blocked["error"]

    file_blocked = httpx.post(
        f"{SANDBOX}/execute",
        json={"code": "def main(inputs):\n    return open('/etc/passwd').read()\n", "inputs": {}, "timeout_sec": 3},
        timeout=10,
    ).json()
    assert file_blocked["ok"] is False

    ok_run = httpx.post(
        f"{SANDBOX}/execute",
        json={
            "code": "def main(inputs):\n    return {'count': len(inputs.get('items', []))}",
            "inputs": {"items": [1, 2, 3]},
            "timeout_sec": 3,
        },
        timeout=10,
    ).json()
    assert ok_run == {"ok": True, "result": {"count": 3}}

    # 通过画布 DSL 触发代码节点：主进程不执行，必须经过独立 runner
    dev = await login(client, "dev_suba", "Dev@123")
    agent = await find_agent(client, dev, "制度问答助手")
    dsl = {
        "dsl_version": "3.0",
        "mode": "workflow",
        "nodes": [
            {"id": "start", "type": "start", "position": {"x": 0, "y": 0}, "config": {}},
            {
                "id": "code_1",
                "type": "code_python",
                "position": {"x": 200, "y": 0},
                "config": {
                    "timeout_sec": 3,
                    "inputs": {},
                    "code": "import socket\ndef main(inputs):\n    return {}\n",
                },
            },
            {"id": "reply_1", "type": "reply", "position": {"x": 400, "y": 0}, "config": {"content_template": "ok"}},
        ],
        "edges": [
            {"source": "start", "target": "code_1"},
            {"source": "code_1", "target": "reply_1"},
        ],
    }
    resp, events = await _chat(client, dev, agent["id"], "触发代码节点", dsl)
    assert resp.status_code == 200
    assert any(e["type"] == "error" and "禁止导入模块" in e.get("message", "") for e in events)


async def test_tool_double_auth_isolates_by_user_context(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    fin = await login(client, "fin_subb", "Fin@123")

    tools = (await client.get("/api/v1/tools", headers=auth(dev))).json()["data"]
    erp = next(t for t in tools if "ERP" in t["name"])

    r_dev = (await client.post(f"/api/v1/tools/{erp['id']}/test", headers=auth(dev), json={"params": {}})).json()["data"]
    r_fin = (await client.post(f"/api/v1/tools/{erp['id']}/test", headers=auth(fin), json={"params": {}})).json()["data"]

    subs_dev = {row["subsidiary"] for row in r_dev["result"]}
    subs_fin = {row["subsidiary"] for row in r_fin["result"]}
    assert subs_dev == {"10000000-0000-0000-0000-000000000002"}
    assert subs_fin == {"10000000-0000-0000-0000-000000000003"}
    assert subs_dev.isdisjoint(subs_fin)
    assert r_dev["credential_status"].startswith("已托管")
    assert "erp-prod" not in str(r_dev)
