"""智域灵枢 · BGE 中文 Embedding 服务（全离线）。

- 模型目录默认 /models/bge（compose 挂载 lingshu-hub-docker/embedding/bge-large-zh-v1.5；
  若放入 BAAI/bge-m3 模型目录，直接把 MODEL_PATH 指过去即可，输出同为 1024 维）
- 同时提供自定义 /embed 与 OpenAI 兼容 /v1/embeddings
- 启动时强制 HF_HUB_OFFLINE / TRANSFORMERS_OFFLINE，绝不访问外部模型仓库
"""

from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager
from typing import Any

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import numpy as np  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
from sentence_transformers import SentenceTransformer  # noqa: E402

MODEL_PATH = os.getenv("MODEL_PATH", "/models/bge")
MODEL_NAME = os.getenv("MODEL_NAME", "BAAI/bge-m3")
QUERY_PREFIX = os.getenv("BGE_QUERY_PREFIX", "")

_model: SentenceTransformer | None = None
_lock = threading.Lock()


def get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                _model = SentenceTransformer(MODEL_PATH, device=os.getenv("DEVICE", "cpu"))
    return _model


@asynccontextmanager
async def lifespan(_: FastAPI):
    # 启动预热，避免首个请求承担模型加载耗时
    get_model()
    yield


app = FastAPI(title="LingShu BGE Embedding", version="3.1.0", lifespan=lifespan)


class EmbedRequest(BaseModel):
    texts: list[str] = Field(default_factory=list)
    query: bool = False


class OpenAIEmbedRequest(BaseModel):
    model: str = ""
    input: str | list[str]
    query: bool = False


def _encode(texts: list[str], query: bool) -> list[list[float]]:
    if not texts:
        return []
    model = get_model()
    prepared = [QUERY_PREFIX + t if (query and QUERY_PREFIX) else t for t in texts]
    vectors = model.encode(
        prepared,
        normalize_embeddings=True,
        batch_size=int(os.getenv("EMBED_BATCH_SIZE", "8")),
        show_progress_bar=False,
    )
    return np.asarray(vectors, dtype="float32").tolist()


@app.get("/health")
def health() -> dict:
    loaded = _model is not None
    dim = 0
    if loaded:
        try:
            getter = getattr(_model, "get_embedding_dimension", None) or _model.get_sentence_embedding_dimension
            dim = int(getter() or 0)
        except Exception:
            dim = 0
    return {"ok": True, "model": MODEL_NAME, "model_path": MODEL_PATH, "loaded": loaded, "dim": dim, "offline": True}


@app.post("/embed")
def embed(req: EmbedRequest) -> dict[str, Any]:
    vectors = _encode(req.texts, req.query)
    return {
        "embeddings": vectors,
        "dim": len(vectors[0]) if vectors else 0,
        "model": MODEL_NAME,
    }


@app.post("/v1/embeddings")
def openai_embeddings(req: OpenAIEmbedRequest) -> dict[str, Any]:
    texts = [req.input] if isinstance(req.input, str) else list(req.input)
    vectors = _encode(texts, req.query)
    return {
        "object": "list",
        "model": req.model or MODEL_NAME,
        "data": [{"object": "embedding", "index": i, "embedding": vec} for i, vec in enumerate(vectors)],
        "usage": {"prompt_tokens": sum(len(t) for t in texts), "total_tokens": sum(len(t) for t in texts)},
    }
