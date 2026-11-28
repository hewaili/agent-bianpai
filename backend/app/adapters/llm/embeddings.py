from __future__ import annotations

import hashlib
import math
import re
import time

import httpx

from app.core.config import settings

_WORD_RE = re.compile(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]")

# BGE 服务熔断：连续不可用时短暂回退哈希向量，避免每次请求都等超时
_DISABLED_UNTIL = 0.0
_LAST_PROVIDER = "unknown"
_LAST_ERROR = ""


def tokenize(text: str) -> list[str]:
    """轻量中英混合分词：英文/数字按词，中文按单字 + 双字 bigram（仅用于关键词加权）。"""
    tokens = _WORD_RE.findall((text or "").lower())
    cjk = [t for t in tokens if len(t) == 1 and "\u4e00" <= t <= "\u9fff"]
    bigrams = [cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)]
    return tokens + bigrams


def hash_embed_text(text: str, dim: int | None = None) -> list[float]:
    """离线兜底向量：确定性哈希，保证未启动 BGE 服务时系统仍可完整演示。"""
    dim = dim or settings.embedding_dim
    vec = [0.0] * dim
    for tok in tokenize(text):
        digest = hashlib.sha1(tok.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign * (1.0 + min(len(tok), 6) * 0.1)
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def hash_embed_texts(texts: list[str]) -> list[list[float]]:
    return [hash_embed_text(t) for t in texts]


async def embed_texts(texts: list[str], *, query: bool = False) -> list[list[float]]:
    """优先调用本地 BGE 的 OpenAI 兼容 /v1/embeddings；不可用时熔断回退哈希向量。"""
    global _DISABLED_UNTIL, _LAST_PROVIDER, _LAST_ERROR
    if not texts:
        return []

    base_url = (settings.embedding_base_url or "").rstrip("/")
    if base_url and time.monotonic() >= _DISABLED_UNTIL:
        try:
            async with httpx.AsyncClient(timeout=settings.embedding_timeout_sec) as client:
                resp = await client.post(
                    base_url + "/v1/embeddings",
                    json={
                        "model": settings.local_embedding_model,
                        "input": texts,
                        "query": query,
                    },
                )
                resp.raise_for_status()
                payload = resp.json()
            items = sorted(payload.get("data") or [], key=lambda x: x.get("index", 0))
            vectors = [item.get("embedding") or [] for item in items]
            if len(vectors) != len(texts):
                raise ValueError(f"返回向量数量不匹配：{len(vectors)} != {len(texts)}")
            for v in vectors:
                if len(v) != settings.embedding_dim:
                    raise ValueError(
                        f"向量维度不匹配：{len(v)} != VECTOR({settings.embedding_dim})"
                    )
            _LAST_PROVIDER = "local_bge"
            _LAST_ERROR = ""
            return vectors
        except Exception as exc:  # noqa: BLE001
            _DISABLED_UNTIL = time.monotonic() + 30
            _LAST_PROVIDER = "hash"
            _LAST_ERROR = str(exc)
            print(f"[embedding] 本地 BGE 不可用，30 秒内回退哈希向量：{exc}")

    return hash_embed_texts(texts)


async def embed_text(text: str, *, query: bool = False) -> list[float]:
    vectors = await embed_texts([text], query=query)
    return vectors[0]


def embedding_provider_info() -> dict:
    return {
        "base_url": settings.embedding_base_url or "（未配置，使用哈希向量）",
        "model": settings.local_embedding_model,
        "dim": settings.embedding_dim,
        "provider": "local_bge" if settings.embedding_base_url else "hash",
        "last_used": _LAST_PROVIDER,
        "last_error": _LAST_ERROR,
        "circuit_open": time.monotonic() < _DISABLED_UNTIL,
    }


def reset_embedding_circuit() -> None:
    global _DISABLED_UNTIL, _LAST_ERROR
    _DISABLED_UNTIL = 0.0
    _LAST_ERROR = ""
