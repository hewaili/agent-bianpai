"""本地精排：优先调用 bge-reranker-v2-m3 本地服务，缺省使用可解释的 Mock 精排。

严禁调用任何外部云端 Rerank API。
"""

from __future__ import annotations

import re
import time

import httpx
import jieba

from app.core.config import settings
from app.modules.dms_kb.text_index import query_tokens

_CODE_RE = re.compile(r"[A-Z]{2,4}-\d{4,6}-[A-Z0-9]+")

_DISABLED_UNTIL = 0.0
_LAST_PROVIDER = "mock_reranker"
_LAST_ERROR = ""


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value or 0.0)))


def mock_rerank_scores(query: str, candidates: list[dict]) -> list[float]:
    """可解释的本地 Mock 精排：词重叠 + 图号精确命中 + 双路分数加权。"""
    q_tokens = query_tokens(query)
    q_set = {t.lower() for t in q_tokens}
    codes = _CODE_RE.findall(query or "")
    scores: list[float] = []
    for cand in candidates:
        content = cand.get("content", "") or ""
        lower = content.lower()
        doc_tokens = {t.lower() for t in jieba.cut_for_search(content)}
        overlap = len(q_set & doc_tokens) / max(1, len(q_set))
        exact_code = 1.0 if any(code in content for code in codes) else 0.0
        phrase_hit = 1.0 if any(t in lower for t in q_set if len(t) >= 2) else 0.0
        score = (
            0.30
            + 0.38 * overlap
            + 0.20 * _clamp(cand.get("vector_score", 0.0))
            + 0.25 * exact_code
            + 0.05 * _clamp(cand.get("trgm_score", 0.0))
            + 0.03 * phrase_hit
        )
        scores.append(round(min(0.99, score), 4))
    return scores


async def rerank(query: str, candidates: list[dict]) -> dict:
    """返回 {results, provider}；results 已按精排分数降序。"""
    global _DISABLED_UNTIL, _LAST_PROVIDER, _LAST_ERROR
    if not candidates:
        return {"results": [], "provider": _LAST_PROVIDER}

    scores: list[float] | None = None
    provider = "mock_reranker"
    base_url = (settings.reranker_base_url or "").rstrip("/")
    if base_url and time.monotonic() >= _DISABLED_UNTIL:
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(
                    base_url + "/rerank",
                    json={"query": query, "documents": [c["content"] for c in candidates]},
                )
                resp.raise_for_status()
                payload = resp.json()
            raw_scores = payload.get("scores")
            if raw_scores is None and payload.get("results"):
                ordered = sorted(payload["results"], key=lambda r: r.get("index", 0))
                raw_scores = [r.get("score", 0.0) for r in ordered]
            if not raw_scores or len(raw_scores) != len(candidates):
                raise ValueError("精排返回分数数量不匹配")
            scores = [round(_clamp(s), 4) for s in raw_scores]
            provider = "local_bge_reranker"
            _LAST_PROVIDER = provider
            _LAST_ERROR = ""
        except Exception as exc:  # noqa: BLE001
            _DISABLED_UNTIL = time.monotonic() + 30
            _LAST_ERROR = str(exc)
            print(f"[reranker] 本地精排不可用，30 秒内使用 Mock：{exc}")

    if scores is None:
        scores = mock_rerank_scores(query, candidates)
        provider = "mock_reranker"
        _LAST_PROVIDER = provider

    ranked = sorted(
        ({"candidate": c, "rerank_score": s} for c, s in zip(candidates, scores)),
        key=lambda x: x["rerank_score"],
        reverse=True,
    )
    return {"results": ranked, "provider": provider}


def reranker_provider_info() -> dict:
    return {
        "base_url": settings.reranker_base_url or "（未配置，使用 Mock 精排）",
        "provider": "local_bge_reranker" if settings.reranker_base_url else "mock_reranker",
        "last_used": _LAST_PROVIDER,
        "threshold": settings.rerank_score_threshold,
        "last_error": _LAST_ERROR,
        "circuit_open": time.monotonic() < _DISABLED_UNTIL,
    }
