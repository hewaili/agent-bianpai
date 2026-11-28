"""智域灵枢 · 本地 bge-reranker-v2-m3 精排服务（全离线）。

模型目录：/models/reranker（compose 挂载 lingshu-hub-docker/embedding/bge-reranker-v2-m3）
未放入模型时不要启动该服务，后端会自动使用 Mock 精排。
"""

from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import numpy as np  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
from sentence_transformers import CrossEncoder  # noqa: E402

MODEL_PATH = os.getenv("MODEL_PATH", "/models/reranker")
MODEL_NAME = os.getenv("MODEL_NAME", "BAAI/bge-reranker-v2-m3")

_model: CrossEncoder | None = None
_lock = threading.Lock()


def get_model() -> CrossEncoder:
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                _model = CrossEncoder(MODEL_PATH, device=os.getenv("DEVICE", "cpu"))
    return _model


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_model()
    yield


app = FastAPI(title="LingShu BGE Reranker", version="3.1.0", lifespan=lifespan)


class RerankRequest(BaseModel):
    query: str
    documents: list[str] = Field(default_factory=list)
    texts: list[str] = Field(default_factory=list)


@app.get("/health")
def health() -> dict:
    return {"ok": True, "model": MODEL_NAME, "model_path": MODEL_PATH, "loaded": _model is not None, "offline": True}


@app.post("/rerank")
def rerank(req: RerankRequest) -> dict:
    documents = req.documents or req.texts
    if not req.query or not documents:
        return {"scores": [], "model": MODEL_NAME, "provider": "bge_reranker"}
    model = get_model()
    logits = model.predict([(req.query, doc) for doc in documents])
    arr = np.asarray(logits, dtype="float64").reshape(-1)
    scores = (1.0 / (1.0 + np.exp(-arr))).tolist()
    return {"scores": [round(float(s), 4) for s in scores], "model": MODEL_NAME, "provider": "bge_reranker"}
