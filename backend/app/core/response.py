from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


def new_trace_id() -> str:
    return "tr_" + datetime.now().strftime("%Y%m%d") + "_" + uuid.uuid4().hex[:8]


class AppError(Exception):
    def __init__(self, message: str, *, code: int = 400, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


def ok(data: Any = None, message: str = "ok", trace_id: str | None = None) -> dict[str, Any]:
    return {"code": 0, "message": message, "data": data, "trace_id": trace_id or new_trace_id()}


def fail(message: str, *, code: int = 400, trace_id: str | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "data": None, "trace_id": trace_id or new_trace_id()}


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=fail(exc.message, code=exc.code))


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    trace_id = new_trace_id()
    return JSONResponse(
        status_code=500,
        content=fail(f"服务内部错误：{type(exc).__name__}", code=500, trace_id=trace_id),
    )
