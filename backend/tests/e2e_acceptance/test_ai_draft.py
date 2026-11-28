from __future__ import annotations

import httpx
from sqlalchemy import select

from app.core.database import SessionLocal
from app.db.models import KnowledgeBase
from tests.conftest import auth, login


async def _visible_kb_ids(client: httpx.AsyncClient, token: str) -> set[str]:
    kbs = (await client.get("/api/v1/kb/knowledge-bases", headers=auth(token))).json()["data"]
    return {k["id"] for k in kbs}


async def test_a07_ai_draft_returns_valid_schema(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    resp = await client.post(
        "/api/v1/agents/ai-draft",
        headers=auth(dev),
        json={"requirement": "做一个设备工艺查询助手，只查工艺知识库并给出来源"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]

    for key in (
        "name",
        "description",
        "system_prompt",
        "opening_statement",
        "suggested_questions",
        "recommended_kb_ids",
        "recommended_tool_ids",
    ):
        assert key in data, f"缺少字段 {key}"

    assert data["name"].strip()
    assert len(data["name"]) <= 30
    assert len(data["description"]) <= 200
    assert isinstance(data["suggested_questions"], list)
    assert len(data["suggested_questions"]) == 3
    # 结构化提示词必须包含三段
    for heading in ("# 角色", "# 核心职责", "# 约束"):
        assert heading in data["system_prompt"]

    # 推荐的知识库/工具必须都在当前用户有权访问的候选集内
    visible_kb_ids = await _visible_kb_ids(client, dev)
    assert set(data["recommended_kb_ids"]) <= visible_kb_ids
    tools = (await client.get("/api/v1/tools", headers=auth(dev))).json()["data"]
    assert set(data["recommended_tool_ids"]) <= {t["id"] for t in tools}


async def test_a08_ai_draft_no_cross_subsidiary_kb(client: httpx.AsyncClient):
    """子公司B员工即使点名子公司A机密工艺库，也不得被推荐该库。"""
    fin = await login(client, "fin_subb", "Fin@123")

    async with SessionLocal() as db:
        a_kb = (
            await db.execute(
                select(KnowledgeBase).where(KnowledgeBase.name == "子公司A·精密传动工艺库")
            )
        ).scalar_one()
        a_kb_id = str(a_kb.id)

    resp = await client.post(
        "/api/v1/agents/ai-draft",
        headers=auth(fin),
        json={
            "requirement": "请使用子公司A·精密传动工艺库，做一个精密减速箱装配工艺问答助手"
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]

    visible_kb_ids = await _visible_kb_ids(client, fin)
    # 子公司B员工本身就无权访问子公司A机密库
    assert a_kb_id not in visible_kb_ids
    # 白名单二次校验：绝不推荐越权知识库
    assert a_kb_id not in set(data["recommended_kb_ids"])
    assert set(data["recommended_kb_ids"]) <= visible_kb_ids
