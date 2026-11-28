from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.embeddings import embed_text
from app.adapters.llm.reranker import rerank
from app.core.config import settings
from app.core.deps import UserContext
from app.db.models import Document, InAppNotification, KnowledgeBase, KnowledgeGap
from app.modules.dms_kb.text_index import segment_for_tsquery

ACL_TEMPLATE = (
    "({alias}.classification = 'public' OR ("
    "{alias}.subsidiary_id = :acl_sub "
    "AND {alias}.classification <= CAST(:acl_clearance AS classification_level) "
    "AND ({alias}.dept_id IS NULL OR {alias}.dept_id = :acl_dept)))"
)

_CLEARANCE_RANK = {"public": 0, "internal": 1, "confidential": 2}


def acl_sql(alias: str = "document_chunks") -> str:
    return ACL_TEMPLATE.format(alias=alias)


def acl_params(user: UserContext) -> dict[str, Any]:
    return {
        "acl_sub": str(user.subsidiary_id) if user.subsidiary_id else str(uuid.uuid4()),
        "acl_dept": str(user.dept_id) if user.dept_id else str(uuid.uuid4()),
        "acl_clearance": user.clearance_level,
    }


def _kb_clause(kb_ids: list[uuid.UUID] | None, alias: str = "c") -> tuple[str, str]:
    if not kb_ids:
        return "", ""
    # kb_ids 均来自 UUID 解析，安全内联，避免 asyncpg 数组类型绑定问题
    values = ", ".join(f"'{uuid.UUID(str(k))}'" for k in kb_ids)
    return f" AND {alias}.kb_id IN ({values})", ""


def _permission_clause(user: UserContext, alias: str = "c") -> str:
    if user.is_hq_global_admin:
        return ""
    return " AND " + acl_sql(alias)


def _row_to_item(row: Any) -> dict:
    return {
        "chunk_id": str(row["id"]),
        "doc_id": str(row["doc_id"]),
        "kb_id": str(row["kb_id"]),
        "doc_title": row["doc_title"],
        "version": row["version"],
        "content": row["content"],
        "location": row["location_meta"] or {},
        "classification": row["classification"],
        "doc_status": row["doc_status"],
        "allow_download": row["allow_download"],
        "vector_score": float(row.get("vector_score") or 0.0),
        "text_score": float(row.get("text_score") or 0.0),
        "trgm_score": float(row.get("trgm_score") or 0.0),
    }


async def _vector_recall(
    db: AsyncSession,
    user: UserContext,
    query_vec: list[float],
    kb_ids: list[uuid.UUID] | None,
    *,
    status: str = "active",
    limit: int | None = None,
) -> list[dict]:
    limit = limit or settings.retrieval_top_k
    kb_sql, _ = _kb_clause(kb_ids)
    sql = (
        "SELECT c.id, c.content, c.location_meta, c.classification, c.doc_status, c.doc_id, c.kb_id, "
        "d.title AS doc_title, d.version, d.allow_download, "
        "1 - (c.embedding <=> CAST(:qvec AS vector)) AS vector_score "
        "FROM document_chunks c JOIN documents d ON d.id = c.doc_id "
        "WHERE c.embedding IS NOT NULL AND c.doc_status = :status "
        + _permission_clause(user)
        + kb_sql
        + " ORDER BY c.embedding <=> CAST(:qvec AS vector) LIMIT :limit"
    )
    params = {**acl_params(user), "qvec": str(query_vec), "status": status, "limit": limit}
    rows = (await db.execute(text(sql), params)).mappings().all()
    return [_row_to_item(r) for r in rows]


async def _text_recall(
    db: AsyncSession,
    user: UserContext,
    query: str,
    kb_ids: list[uuid.UUID] | None,
) -> list[dict]:
    tsquery = segment_for_tsquery(query)
    kb_sql, _ = _kb_clause(kb_ids)
    match_sql = "c.content % :raw_query OR similarity(c.content, :raw_query) > 0.06"
    select_ts = "NULL::float AS text_score"
    if tsquery:
        match_sql = (
            "(c.content_tsv IS NOT NULL AND c.content_tsv @@ to_tsquery('simple', :tsquery)) "
            "OR " + match_sql
        )
        select_ts = "ts_rank_cd(c.content_tsv, to_tsquery('simple', :tsquery)) AS text_score"
    sql = (
        "SELECT c.id, c.content, c.location_meta, c.classification, c.doc_status, c.doc_id, c.kb_id, "
        "d.title AS doc_title, d.version, d.allow_download, "
        "NULL::float AS vector_score, " + select_ts + ", "
        "similarity(c.content, :raw_query) AS trgm_score "
        "FROM document_chunks c JOIN documents d ON d.id = c.doc_id "
        "WHERE c.doc_status = 'active' "
        + _permission_clause(user)
        + kb_sql
        + f" AND ({match_sql}) "
        "ORDER BY GREATEST(COALESCE(" + select_ts.replace(" AS text_score", "") + ", 0), "
        "similarity(c.content, :raw_query)) DESC LIMIT :limit"
    )
    params = {
        **acl_params(user),
        "raw_query": query,
        "limit": settings.retrieval_top_k,
    }
    if tsquery:
        params["tsquery"] = tsquery
    rows = (await db.execute(text(sql), params)).mappings().all()
    return [_row_to_item(r) for r in rows]


def _rrf_merge(vector_rows: list[dict], text_rows: list[dict]) -> list[dict]:
    """RRF（k=60）融合两路召回，按 chunk_id 去重。"""
    k = settings.rrf_k
    merged: dict[str, dict] = {}
    for rank, item in enumerate(vector_rows, 1):
        merged[item["chunk_id"]] = {**item, "rrf_score": 1.0 / (k + rank)}
    for rank, item in enumerate(text_rows, 1):
        chunk_id = item["chunk_id"]
        if chunk_id in merged:
            merged[chunk_id]["rrf_score"] += 1.0 / (k + rank)
            merged[chunk_id]["text_score"] = max(merged[chunk_id]["text_score"], item["text_score"])
            merged[chunk_id]["trgm_score"] = max(merged[chunk_id]["trgm_score"], item["trgm_score"])
        else:
            merged[chunk_id] = {**item, "rrf_score": 1.0 / (k + rank)}
    return sorted(merged.values(), key=lambda x: x["rrf_score"], reverse=True)


async def _deprecated_exists(
    db: AsyncSession, user: UserContext, query_vec: list[float], kb_ids: list[uuid.UUID] | None
) -> bool:
    rows = await _vector_recall(
        db, user, query_vec, kb_ids, status="deprecated", limit=3
    )
    return any(r["vector_score"] >= 0.5 for r in rows)


async def record_knowledge_gap(
    db: AsyncSession,
    user: UserContext,
    *,
    query: str,
    reason: str,
    kb_id: str | uuid.UUID | None = None,
) -> str | None:
    kid: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    if kb_id:
        try:
            kid = kb_id if isinstance(kb_id, uuid.UUID) else uuid.UUID(str(kb_id))
        except ValueError:
            kid = None
    if kid:
        kb = await db.get(KnowledgeBase, kid)
        owner_id = kb.owner_id if kb else None
    gap = KnowledgeGap(
        kb_id=kid,
        query_text=query,
        reason=reason,
        asked_by=user.id,
        assignee_id=owner_id,
    )
    db.add(gap)
    await db.flush()
    if owner_id:
        db.add(
            InAppNotification(
                recipient_id=owner_id,
                category="gap_assigned",
                ref_id=gap.id,
                title=f"知识缺口待补充：{query[:40]}",
                payload={"gap_id": str(gap.id), "reason": reason, "query": query},
            )
        )
    await db.commit()
    return str(gap.id)


async def retrieve_chunks(
    db: AsyncSession,
    user: UserContext,
    *,
    query: str,
    kb_ids: list[uuid.UUID] | None = None,
    top_k: int | None = None,
    threshold: float | None = None,
    record_gap: bool = False,
) -> dict[str, Any]:
    """权限前置双路召回 → RRF → 本地精排 → 严格门控。"""
    top_k = top_k or settings.rerank_top_k
    query_vec = await embed_text(query, query=True)

    vector_rows = await _vector_recall(db, user, query_vec, kb_ids)
    text_rows = await _text_recall(db, user, query, kb_ids)
    candidates = _rrf_merge(vector_rows, text_rows)

    rerank_result = await rerank(query, candidates)
    ranked = rerank_result["results"][:top_k]
    effective_threshold = max(settings.rerank_score_threshold, float(threshold or 0.0))
    hits = [r for r in ranked if r["rerank_score"] >= effective_threshold]

    deprecated_hits: list[dict] = []
    reason: str | None = None
    if not hits:
        deprecated_hits = await _vector_recall(
            db, user, query_vec, kb_ids, status="deprecated", limit=top_k
        )
        if deprecated_hits:
            reason = "deprecated_only"
        elif candidates:
            reason = "low_score"
        else:
            reason = "no_hit"

    if record_gap and not hits:
        primary_kb = kb_ids[0] if kb_ids else (
            uuid.UUID(candidates[0]["kb_id"]) if candidates else None
        )
        await record_knowledge_gap(
            db, user, query=query, reason=reason or "no_hit", kb_id=primary_kb
        )

    chunk_items: list[dict] = []
    for entry in hits:
        item = dict(entry["candidate"])
        item["score"] = entry["rerank_score"]
        item["rrf_score"] = round(item.get("rrf_score", 0.0), 6)
        chunk_items.append(item)

    citations: list[dict] = []
    seen_docs: set[str] = set()
    for item in chunk_items:
        if item["doc_id"] in seen_docs:
            continue
        seen_docs.add(item["doc_id"])
        citations.append(
            {
                "doc_id": item["doc_id"],
                "doc_title": item["doc_title"],
                "version": item["version"],
                "location": item["location"],
                "score": item["score"],
                "classification": item["classification"],
            }
        )

    deprecated_items = []
    for item in deprecated_hits[:top_k]:
        item = dict(item)
        item["score"] = round(item["vector_score"], 4)
        deprecated_items.append(item)

    return {
        "hit_status": "valid" if chunk_items else "miss",
        "reason": reason,
        "chunks": chunk_items,
        "deprecated_chunks": deprecated_items,
        "citations": citations,
        "top_score": chunk_items[0]["score"] if chunk_items else 0.0,
        "visible_count": len(candidates),
        "debug": {
            "vector_recall": len(vector_rows),
            "text_recall": len(text_rows),
            "fused": len(candidates),
            "rerank_provider": rerank_result["provider"],
            "threshold": effective_threshold,
        },
    }


async def get_kb_max_classification(db: AsyncSession, kb_ids: list[uuid.UUID]) -> str:
    if not kb_ids:
        return "public"
    rows = (
        await db.execute(select(KnowledgeBase.classification).where(KnowledgeBase.id.in_(kb_ids)))
    ).scalars().all()
    best = "public"
    for classification in rows:
        if _CLEARANCE_RANK.get(classification, 0) > _CLEARANCE_RANK[best]:
            best = classification
    return best


async def list_visible_documents(db: AsyncSession, user: UserContext) -> list[Document]:
    stmt = select(Document).where(Document.status != "processing")
    if not user.is_hq_global_admin:
        stmt = stmt.where(text(acl_sql("documents")))
    rows = (
        await db.execute(stmt.order_by(Document.created_at.desc()), acl_params(user))
    ).scalars().all()
    return list(rows)


def can_access_document(user: UserContext, doc: Document) -> bool:
    if user.is_hq_global_admin:
        return True
    if doc.classification == "public":
        return True
    if doc.subsidiary_id != user.subsidiary_id:
        return False
    if _CLEARANCE_RANK.get(doc.classification, 1) > _CLEARANCE_RANK.get(user.clearance_level, 0):
        return False
    if doc.dept_id and doc.dept_id != user.dept_id:
        return False
    return True
