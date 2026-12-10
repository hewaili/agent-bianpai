from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.bootstrap import bootstrap
from app.adapters.llm.embeddings import embedding_provider_info
from app.adapters.llm.reranker import reranker_provider_info
from app.core.config import settings
from app.core.response import (
    AppError,
    app_error_handler,
    new_trace_id,
    ok,
    unhandled_error_handler,
)
from app.modules.agent_engine.router import router as agent_router
from app.modules.agent_engine.workflow_router import router as workflow_router
from app.modules.ai_gateway.router import router as gateway_router
from app.modules.airgap.router import router as airgap_router
from app.modules.audit_ops.router import router as audit_router
from app.modules.audit_ops.billing_router import router as billing_router
from app.modules.auth_org.router import router as auth_router
from app.modules.digital_employee.inbox_router import router as inbox_router
from app.modules.digital_employee.router import router as de_router
from app.modules.digital_employee.scheduler import shutdown_scheduler, start_scheduler
from app.modules.digital_employee.service import checkpointer_kind, init_checkpointer
from app.modules.dms_kb.router import router as dms_router
from app.modules.marketplace.router import router as market_router
from app.modules.marketplace.request_router import router as market_request_router
from app.modules.tools_sandbox.router import router as tools_router

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


@asynccontextmanager
async def lifespan(app: FastAPI):
    await bootstrap()
    kind = await init_checkpointer()
    cron_count = await start_scheduler()
    print(f"[LingShu] 启动完成 · AIRGAP_MODE={settings.airgap_mode} · Checkpointer={kind} · 定时数字员工={cron_count}")
    yield
    shutdown_scheduler()


app = FastAPI(
    title="智域灵枢 · 企业私域智能体中枢平台",
    version="3.1.0",
    description="模块化单体后端：M1-M9 全模块 + LangGraph 双引擎编排 + Fail-Closed AI 网关",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Trace-Id"],
)


@app.middleware("http")
async def trace_middleware(request: Request, call_next):
    trace_id = new_trace_id()
    request.state.trace_id = trace_id
    response = await call_next(request)
    response.headers["X-Trace-Id"] = trace_id
    return response


app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(Exception, unhandled_error_handler)

for r in (
    auth_router,
    dms_router,
    agent_router,
    workflow_router,
    gateway_router,
    tools_router,
    de_router,
    inbox_router,
    market_router,
    market_request_router,
    airgap_router,
    audit_router,
    billing_router,
):
    app.include_router(r)


@app.get("/health")
async def health():
    return ok(
        {
            "status": "up",
            "airgap_mode": settings.airgap_mode,
            "mock_local_gpu_down": settings.mock_local_gpu_down,
            "checkpointer": checkpointer_kind(),
            "identity_provider": settings.identity_provider,
            "notify_provider": settings.notify_provider,
            "embedding": embedding_provider_info(),
            "reranker": reranker_provider_info(),
        }
    )


@app.get("/api/v1/system/info")
async def system_info():
    return ok(
        {
            "name": "智域灵枢 LingShu Hub",
            "version": "3.1.0",
            "airgap_mode": settings.airgap_mode,
            "checkpointer": checkpointer_kind(),
            "stack": {
                "backend": "Python 3.12 + FastAPI + SQLAlchemy 2.0 (asyncpg)",
                "ai": "LangGraph StateGraph + 双路网关",
                "db": "PostgreSQL 16 + pgvector",
                "sandbox": "independent network-none runner",
            },
        }
    )
