from __future__ import annotations

import uuid

import httpx
from sqlalchemy import select

from app.core.database import SessionLocal
from app.db.models import Document, DocumentChunk, KnowledgeGap, KnowledgeBase
from tests.conftest import auth, login


async def _policy_kb_id(client: httpx.AsyncClient, token: str) -> str:
    kbs = (await client.get("/api/v1/kb/knowledge-bases", headers=auth(token))).json()["data"]
    kb = next(k for k in kbs if k["name"] == "集团制度库")
    return kb["id"]


async def _upload(
    client: httpx.AsyncClient,
    token: str,
    kb_id: str,
    title: str,
    content: str,
    classification: str = "public",
) -> dict:
    resp = await client.post(
        "/api/v1/kb/documents",
        headers=auth(token),
        files={"file": (f"{title}.md", content.encode("utf-8"), "text/markdown")},
        data={
            "kb_id": kb_id,
            "title": title,
            "classification": classification,
            "folder_path": "/测试",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


async def _delete_document(doc_id: str) -> None:
    async with SessionLocal() as db:
        doc = await db.get(Document, uuid.UUID(doc_id))
        if doc:
            await db.delete(doc)
            await db.commit()


async def test_cross_tenant_confidential_search_returns_empty_200(client: httpx.AsyncClient):
    fin = await login(client, "fin_subb", "Fin@123")
    resp = await client.post(
        "/api/v1/kb/search",
        headers=auth(fin),
        json={"query": "RV-3200 装配扭矩要求是多少？"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["hit_status"] == "miss"
    assert data["chunks"] == []
    assert data["citations"] == []
    titles = [c["doc_title"] for c in data["chunks"]]
    assert not any("减速箱" in t or "工艺卡" in t for t in titles)


async def test_exact_drawing_number_ranks_top1_and_table_preserved(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    resp = await client.post("/api/v1/kb/search", headers=auth(dev), json={"query": "HX-2048-A1"})
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["hit_status"] == "valid"
    assert data["chunks"], "精确图号必须命中"
    top = data["chunks"][0]
    assert "HX-2048-A1" in top["content"]
    assert top["score"] >= 0.65
    assert data["debug"]["rerank_provider"] in ("mock_reranker", "local_bge_reranker")

    # Markdown 表格必须整块保留（两行数据不得被腰斩）
    async with SessionLocal() as db:
        rows = (
            await db.execute(select(DocumentChunk).where(DocumentChunk.doc_id == uuid.UUID(top["doc_id"])))
        ).scalars().all()
        assert any(
            "| HX-2048-A1 | HX-2048 |" in c.content and "| RV-3200-2026-A01 |" in c.content
            for c in rows
        ), "Markdown 表格被拆分"
        # 向量写入必须使用原始切片，全文列使用 jieba 预分词
        assert any(c.content_tsv is not None and "hx2048a1" in str(c.content_tsv) for c in rows)


async def test_deprecated_only_triggers_strict_reject_and_gap(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    kb_id = await _policy_kb_id(client, dev)
    marker = "量子纠缠实验室的采购审批流程包括立项、审批与验收三个环节。"
    title = f"临时废止测试文档-{uuid.uuid4().hex[:6]}"
    doc = await _upload(
        client, dev, kb_id, title,
        f"# 量子纠缠采购审批流程\n\n{marker}\n\n## 审批节点\n\n立项审批、合规审批、验收审批。",
        classification="public",
    )
    try:
        patch = await client.patch(
            f"/api/v1/kb/documents/{doc['id']}/status",
            headers=auth(dev),
            json={"status": "deprecated"},
        )
        assert patch.status_code == 200, patch.text
        async with SessionLocal() as db:
            chunks = (
                await db.execute(select(DocumentChunk).where(DocumentChunk.doc_id == uuid.UUID(doc["id"])))
            ).scalars().all()
            assert chunks and all(c.doc_status == "deprecated" for c in chunks), "废止状态未同步切片"

        query = "量子纠缠实验室的采购审批流程是什么？"
        search = await client.post(
            "/api/v1/kb/search",
            headers=auth(dev),
            json={"query": query, "kb_ids": [kb_id]},
        )
        assert search.status_code == 200, search.text
        data = search.json()["data"]
        assert data["hit_status"] == "miss"
        assert data["reason"] == "deprecated_only"
        assert data["chunks"] == []

        gaps = (await client.get("/api/v1/kb/gaps", headers=auth(dev))).json()["data"]
        matched = [
            g for g in gaps
            if g["query_text"] == query and g["reason"] == "deprecated_only"
        ]
        assert matched, "严格拒答后必须自动写入知识缺口"
    finally:
        await _delete_document(doc["id"])


async def test_confidential_download_without_approval_returns_403(client: httpx.AsyncClient):
    dev = await login(client, "dev_suba", "Dev@123")
    docs = (await client.get("/api/v1/kb/documents", headers=auth(dev))).json()["data"]
    confidential = next(
        d for d in docs if d["classification"] == "confidential" and "减速箱" in d["title"]
    )
    resp = await client.get(
        f"/api/v1/kb/documents/{confidential['id']}/download", headers=auth(dev)
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == 403

    preview = await client.get(
        f"/api/v1/kb/documents/{confidential['id']}/preview", headers=auth(dev)
    )
    assert preview.status_code == 200
    assert preview.json()["data"]["watermark"]["employee_no"] == "SUBA-2048"
    assert preview.json()["data"]["download_allowed"] is False
