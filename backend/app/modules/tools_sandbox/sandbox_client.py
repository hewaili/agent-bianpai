from __future__ import annotations

import httpx

from app.core.config import settings
from app.core.response import AppError


async def run_python(code: str, inputs: dict, timeout_sec: int = 5) -> dict:
    """所有用户自定义 Python 代码只能发往独立无网 sandbox-runner 容器执行。"""
    timeout_sec = max(1, min(int(timeout_sec or 5), 10))
    try:
        async with httpx.AsyncClient(timeout=timeout_sec + 5) as client:
            resp = await client.post(
                settings.sandbox_runner_url.rstrip("/") + "/execute",
                json={"code": code, "inputs": inputs, "timeout_sec": timeout_sec},
            )
    except httpx.HTTPError as exc:
        raise AppError(f"无网沙箱不可用：{exc}", code=503, status_code=503) from exc

    if resp.status_code != 200:
        raise AppError("沙箱执行失败", code=400, status_code=400)
    data = resp.json()
    if not data.get("ok"):
        raise AppError(f"代码节点执行异常：{data.get('error')}", code=400, status_code=400)
    return data.get("result") or {}
