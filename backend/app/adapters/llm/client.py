from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.core.config import settings


class LocalModelUnavailableError(RuntimeError):
    """本地推理不可用：必须 Fail-Closed，禁止降级云端。"""


class CloudModelUnavailableError(RuntimeError):
    """外部云端不可用：直接报错，不静默降级。"""


# 测试可断言的调用计数与最近一次入参（出云前已由网关脱敏）
cloud_call_count = 0
local_call_count = 0
last_cloud_messages: list[dict[str, str]] = []
last_local_messages: list[dict[str, str]] = []


def reset_counters() -> None:
    global cloud_call_count, local_call_count
    cloud_call_count = 0
    local_call_count = 0
    last_cloud_messages.clear()
    last_local_messages.clear()


def _chunk_text(text: str, size: int = 6) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)] or [""]


def _to_lc_messages(messages: list[dict[str, str]]) -> list[Any]:
    out: list[Any] = []
    for m in messages:
        role = m.get("role", "user")
        content = m.get("content", "")
        if role == "system":
            out.append(SystemMessage(content=content))
        elif role == "assistant":
            out.append(AIMessage(content=content))
        else:
            out.append(HumanMessage(content=content))
    return out


def _build_model(
    base_url: str,
    api_key: str,
    model: str,
    reasoning_effort: str,
    timeout: int,
) -> ChatOpenAI:
    kwargs: dict[str, Any] = {
        "model": model,
        "base_url": base_url,
        "api_key": api_key or "not-needed",
        "temperature": 0.2,
        "streaming": True,
        "timeout": timeout,
        "max_retries": 1,
    }
    if reasoning_effort:
        kwargs["extra_body"] = {"reasoning_effort": reasoning_effort}
    return ChatOpenAI(**kwargs)


async def _astream_text(model: ChatOpenAI, messages: list[dict[str, str]]) -> AsyncIterator[str]:
    async for chunk in model.astream(_to_lc_messages(messages)):
        content = chunk.content
        if isinstance(content, str):
            if content:
                yield content
        elif isinstance(content, list):
            parts: list[str] = []
            for part in content:
                if isinstance(part, dict):
                    text = part.get("text")
                    if isinstance(text, str):
                        parts.append(text)
                elif isinstance(part, str):
                    parts.append(part)
            merged = "".join(parts)
            if merged:
                yield merged


async def _mock_stream(text: str) -> AsyncIterator[str]:
    for piece in _chunk_text(text):
        await asyncio.sleep(0.008)
        yield piece


async def stream_completion(
    messages: list[dict[str, str]],
    *,
    route: str,
    mock_answer: str,
) -> AsyncIterator[str]:
    """统一 OpenAI 兼容流式客户端（langchain_openai.ChatOpenAI）。

    - 配置了真实 base_url + api_key 时一律发起真实模型调用；
    - 仅当 USE_MOCK_ADAPTERS=true 且未配置真实端点时才回退内置 Mock；
    - 本地异常抛 LocalModelUnavailableError（Fail-Closed），云端异常抛 CloudModelUnavailableError。
    """
    global cloud_call_count, local_call_count

    if route == "local_vllm":
        last_local_messages[:] = messages
        if settings.mock_local_gpu_down:
            raise LocalModelUnavailableError("本地推理节点不可用（MOCK_LOCAL_GPU_DOWN=true）")
        if settings.local_llm_base_url:
            local_call_count += 1
            model = _build_model(
                settings.local_llm_base_url,
                settings.local_llm_api_key,
                settings.local_llm_model,
                settings.local_llm_reasoning_effort,
                settings.llm_timeout_sec,
            )
            try:
                async for chunk in _astream_text(model, messages):
                    yield chunk
            except Exception as exc:  # noqa: BLE001
                raise LocalModelUnavailableError(f"本地推理端点异常：{exc}") from exc
            return
        if settings.use_mock_adapters:
            local_call_count += 1
            async for chunk in _mock_stream(mock_answer):
                yield chunk
            return
        raise LocalModelUnavailableError("本地模型未配置（LOCAL_LLM_BASE_URL 为空）")

    # cloud_api
    last_cloud_messages[:] = messages
    if settings.airgap_mode:
        raise CloudModelUnavailableError("AIRGAP_MODE 已开启，禁止访问云端模型")
    if settings.cloud_llm_base_url and settings.cloud_llm_api_key:
        cloud_call_count += 1
        model = _build_model(
            settings.cloud_llm_base_url,
            settings.cloud_llm_api_key,
            settings.cloud_llm_model,
            settings.cloud_llm_reasoning_effort,
            settings.llm_timeout_sec,
        )
        try:
            async for chunk in _astream_text(model, messages):
                yield chunk
        except Exception as exc:  # noqa: BLE001
            raise CloudModelUnavailableError(f"云端模型调用失败：{exc}") from exc
        return
    if settings.use_mock_adapters:
        cloud_call_count += 1
        async for chunk in _mock_stream(mock_answer):
            yield chunk
        return
    raise CloudModelUnavailableError(
        "云端模型未配置（CLOUD_LLM_BASE_URL / CLOUD_LLM_API_KEY）"
    )


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
            elif isinstance(part, str):
                parts.append(part)
        return "".join(parts)
    return ""


async def structured_or_text_completion(
    messages: list[dict[str, str]],
    *,
    route: str,
    schema: type,
    mock_json: str,
) -> tuple[dict[str, Any] | None, str]:
    """AI 草稿专用：优先 with_structured_output，失败降级为普通文本。

    返回 (结构化 dict | None, 原始文本)。结构化成功时文本为空。
    """
    timeout = min(settings.llm_timeout_sec, 30)

    async def _try_structured(model: ChatOpenAI) -> dict[str, Any] | None:
        try:
            structured = model.with_structured_output(schema)
            result = await asyncio.wait_for(
                structured.ainvoke(_to_lc_messages(messages)), timeout=timeout
            )
        except Exception:  # noqa: BLE001  本地小模型可能不支持原生 tool-calling
            return None
        # 兼容 include_raw 包装：{raw, parsed, parsing_error}
        if isinstance(result, dict) and "parsed" in result:
            result = result.get("parsed")
        if hasattr(result, "model_dump"):
            return result.model_dump()
        if isinstance(result, dict):
            return result
        return None

    if route == "local_vllm":
        if settings.mock_local_gpu_down:
            raise LocalModelUnavailableError("本地推理节点不可用（MOCK_LOCAL_GPU_DOWN=true）")
        if settings.local_llm_base_url:
            local_call_count_inc()
            model = _build_model(
                settings.local_llm_base_url,
                settings.local_llm_api_key,
                settings.local_llm_model,
                settings.local_llm_reasoning_effort,
                settings.llm_timeout_sec,
            )
            data = await _try_structured(model)
            if data is not None:
                return data, ""
            try:
                resp = await asyncio.wait_for(
                    model.ainvoke(_to_lc_messages(messages)), timeout=settings.llm_timeout_sec
                )
                return None, _content_text(resp.content)
            except Exception as exc:  # noqa: BLE001
                raise LocalModelUnavailableError(f"本地推理端点异常：{exc}") from exc
        if settings.use_mock_adapters:
            return None, mock_json
        raise LocalModelUnavailableError("本地模型未配置（LOCAL_LLM_BASE_URL 为空）")

    # cloud_api
    if settings.airgap_mode:
        raise CloudModelUnavailableError("AIRGAP_MODE 已开启，禁止访问云端模型")
    if settings.cloud_llm_base_url and settings.cloud_llm_api_key:
        cloud_call_count_inc()
        model = _build_model(
            settings.cloud_llm_base_url,
            settings.cloud_llm_api_key,
            settings.cloud_llm_model,
            settings.cloud_llm_reasoning_effort,
            settings.llm_timeout_sec,
        )
        data = await _try_structured(model)
        if data is not None:
            return data, ""
        try:
            resp = await asyncio.wait_for(
                model.ainvoke(_to_lc_messages(messages)), timeout=settings.llm_timeout_sec
            )
            return None, _content_text(resp.content)
        except Exception as exc:  # noqa: BLE001
            raise CloudModelUnavailableError(f"云端模型调用失败：{exc}") from exc
    if settings.use_mock_adapters:
        return None, mock_json
    raise CloudModelUnavailableError(
        "云端模型未配置（CLOUD_LLM_BASE_URL / CLOUD_LLM_API_KEY）"
    )


def local_call_count_inc() -> None:
    global local_call_count
    local_call_count += 1


def cloud_call_count_inc() -> None:
    global cloud_call_count
    cloud_call_count += 1


def approx_tokens(text: str) -> int:
    return max(1, len(text) // 2)
