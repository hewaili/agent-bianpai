from __future__ import annotations

from fastapi import APIRouter

from app.core.config import settings
from app.core.response import ok
from app.modules.ai_gateway.service import cloud_available, local_available

router = APIRouter(prefix="/api/v1/gateway", tags=["M3 AI 网关"])


@router.get("/models")
async def list_models():
    """返回前端模型下拉可用项；云端在气隙或未配置 Key 时置灰。"""
    cloud_ok = cloud_available()
    local_ok = local_available()
    cloud_reason = None
    if not cloud_ok:
        cloud_reason = (
            "AIRGAP_MODE 已开启，禁止访问云端"
            if settings.airgap_mode
            else "未配置 CLOUD_LLM_API_KEY"
        )
    return ok(
        {
            "airgap_mode": settings.airgap_mode,
            "pii_masking": True,
            "models": [
                {
                    "value": "auto_route",
                    "key": "auto_route",
                    "label": "智能安全双路由（推荐）",
                    "model": "auto",
                    "available": True,
                    "disabled_reason": None,
                },
                {
                    "value": "local",
                    "key": "local",
                    "label": f"本地私有模型 · {settings.local_llm_model}",
                    "model": settings.local_llm_model,
                    "available": local_ok,
                    "disabled_reason": None if local_ok else "未配置 LOCAL_LLM_BASE_URL",
                },
                {
                    "value": "cloud",
                    "key": "cloud",
                    "label": f"外部受控云端 · {settings.cloud_llm_model}",
                    "model": settings.cloud_llm_model,
                    "available": cloud_ok,
                    "disabled_reason": cloud_reason,
                },
            ],
        }
    )
