from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.client import (
    CloudModelUnavailableError,
    LocalModelUnavailableError,
    approx_tokens,
    stream_completion,
    structured_or_text_completion,
)
from app.core.audit import Timer, write_audit
from app.core.config import settings
from app.core.deps import UserContext
from app.core.pii_masker import contains_sensitive, mask_text
from app.core.response import AppError
from app.modules.ai_gateway import billing_service as billing

CLEARANCE_RANK = {"public": 0, "internal": 1, "confidential": 2}

LOCAL_MODELS = {"local", "local_vllm"}
CLOUD_MODELS = {"cloud", "cloud_api"}


def _forced_reason(query: str, kb_max_classification: str) -> str | None:
    """红线：任一命中即锁死本地。"""
    if settings.airgap_mode:
        return "airgap"
    if CLEARANCE_RANK.get(kb_max_classification, 1) >= 1:
        return "kb_classification"
    if contains_sensitive(query):
        return "sensitive"
    return None


def local_available() -> bool:
    return bool(settings.local_llm_base_url) or settings.use_mock_adapters


def cloud_available() -> bool:
    if settings.airgap_mode:
        return False
    return bool(settings.cloud_llm_base_url and settings.cloud_llm_api_key) or settings.use_mock_adapters


def route_decision(
    query: str,
    kb_max_classification: str = "public",
    requested_model: str | None = None,
) -> dict[str, Any]:
    """安全双路由决策：返回 route + 命中的强制原因，供前端展示。"""
    requested = (requested_model or "auto_route").strip() or "auto_route"
    forced = _forced_reason(query, kb_max_classification)
    if forced:
        return {
            "route": "local_vllm",
            "forced_local": True,
            "reason": forced,
            "requested_model": requested,
            "pii_masked": False,
        }
    if requested in LOCAL_MODELS:
        return {
            "route": "local_vllm",
            "forced_local": False,
            "reason": "user_local",
            "requested_model": requested,
            "pii_masked": False,
        }
    if requested in CLOUD_MODELS:
        if cloud_available():
            return {
                "route": "cloud_api",
                "forced_local": False,
                "reason": "user_cloud",
                "requested_model": requested,
                "pii_masked": True,
            }
        return {
            "route": "local_vllm",
            "forced_local": False,
            "reason": "cloud_unavailable",
            "requested_model": requested,
            "pii_masked": False,
        }
    # auto_route
    if cloud_available():
        return {
            "route": "cloud_api",
            "forced_local": False,
            "reason": "auto_route",
            "requested_model": requested,
            "pii_masked": True,
        }
    return {
        "route": "local_vllm",
        "forced_local": False,
        "reason": "auto_local",
        "requested_model": requested,
        "pii_masked": False,
    }


def decide_route(
    query: str,
    kb_max_classification: str = "public",
    requested_model: str | None = None,
) -> str:
    """Fail-Closed 双路由：任一红线命中即锁死本地模型。"""
    return str(route_decision(query, kb_max_classification, requested_model)["route"])


class AIGateway:
    """M3 AI 网关：统一路由、PII 脱敏、Fail-Closed、审计与计量。"""

    async def stream(
        self,
        db: AsyncSession,
        user: UserContext,
        *,
        query: str,
        messages: list[dict[str, str]],
        mock_answer: str,
        kb_max_classification: str = "public",
        requested_model: str | None = None,
        target_id: str | None = None,
        trace_id: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        decision = route_decision(query, kb_max_classification, requested_model)
        route = str(decision["route"])
        timer = Timer()

        # 预算硬拦截预检：超限直接 429（SSE 入口已在路由层先拦一次，此处为统一入口兜底）
        await billing.precheck_budget(db, user, target_id=target_id)

        # 出云前 PII 脱敏（本地模型不出域，保留原文）
        outbound = messages
        pii_masked = False
        if route == "cloud_api":
            outbound = [
                {"role": m["role"], "content": mask_text(m["content"])} for m in messages
            ]
            pii_masked = any(
                masked["content"] != origin["content"]
                for masked, origin in zip(outbound, messages)
            )

        model_name = (
            settings.local_llm_model if route == "local_vllm" else settings.cloud_llm_model
        )
        text_parts: list[str] = []
        try:
            async for chunk in stream_completion(
                outbound, route=route, mock_answer=mock_answer
            ):
                text_parts.append(chunk)
                yield {"type": "token", "text": chunk}
        except LocalModelUnavailableError as exc:
            await write_audit(
                db,
                action_type="llm_call",
                status="error",
                user=user,
                request={"query": query},
                response={"error": str(exc)},
                route_target="blocked_fail_closed",
                target_id=target_id,
                latency_ms=timer.ms,
                trace_id=trace_id,
            )
            await db.commit()
            raise AppError(
                "本地推理节点不可用，出于安全策略已阻断本次请求（禁止降级云端）",
                code=503,
                status_code=503,
            ) from exc
        except CloudModelUnavailableError as exc:
            await write_audit(
                db,
                action_type="llm_call",
                status="error",
                user=user,
                request={"query": query, "messages": outbound},
                response={"error": str(exc)},
                route_target="cloud_api",
                target_id=target_id,
                latency_ms=timer.ms,
                trace_id=trace_id,
            )
            await db.commit()
            raise AppError(f"外部云端模型不可用：{exc}", code=502, status_code=502) from exc

        answer = "".join(text_parts)
        prompt_tokens = approx_tokens(" ".join(m["content"] for m in outbound))
        completion_tokens = approx_tokens(answer)
        # 计量入账：估算费用 -> Redis 部门月度累加 -> 80% 预警（去重）
        metering = await billing.account_usage(db, user, model_name, prompt_tokens, completion_tokens)
        await write_audit(
            db,
            action_type="llm_call",
            status="ok",
            user=user,
            request={"query": query, "messages": outbound},
            response={"answer": answer},
            route_target=route,
            target_id=target_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=metering["total_tokens"],
            model_name=model_name,
            estimated_cost_cny=metering["estimated_cost_cny"],
            latency_ms=timer.ms,
            trace_id=trace_id,
        )
        await db.commit()
        yield {
            "type": "summary",
            "text": answer,
            "route_target": route,
            "route_reason": decision["reason"],
            "forced_local": decision["forced_local"],
            "pii_masked": pii_masked,
            "requested_model": decision["requested_model"],
            "model_name": model_name,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": metering["total_tokens"],
            "estimated_cost_cny": metering["estimated_cost_cny"],
            "latency_ms": timer.ms,
        }

    async def complete(
        self,
        db: AsyncSession,
        user: UserContext,
        *,
        query: str,
        messages: list[dict[str, str]],
        mock_answer: str,
        kb_max_classification: str = "public",
        requested_model: str | None = None,
        target_id: str | None = None,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {}
        async for evt in self.stream(
            db,
            user,
            query=query,
            messages=messages,
            mock_answer=mock_answer,
            kb_max_classification=kb_max_classification,
            requested_model=requested_model,
            target_id=target_id,
        ):
            if evt["type"] == "summary":
                result = evt
        return result


    async def draft(
        self,
        db: AsyncSession,
        user: UserContext,
        *,
        requirement: str,
        messages: list[dict[str, str]],
        schema: type,
        mock_json: str,
        kb_max_classification: str = "public",
        target_id: str | None = None,
    ) -> dict[str, Any]:
        """AI 智能体草稿：走网关路由/PII 脱敏/审计；模型失败时返回 error 由调用方兜底。"""
        decision = route_decision(requirement, kb_max_classification)
        route = str(decision["route"])

        # 预算硬拦截预检（AI 草稿同样计入部门消耗）
        await billing.precheck_budget(db, user, target_id=target_id)

        model_name = (
            settings.local_llm_model if route == "local_vllm" else settings.cloud_llm_model
        )

        outbound = messages
        pii_masked = False
        if route == "cloud_api":
            outbound = [
                {"role": m["role"], "content": mask_text(m["content"])} for m in messages
            ]
            pii_masked = any(
                masked["content"] != origin["content"]
                for masked, origin in zip(outbound, messages)
            )

        timer = Timer()
        data: dict[str, Any] | None = None
        text = ""
        error: str | None = None
        try:
            data, text = await structured_or_text_completion(
                outbound, route=route, schema=schema, mock_json=mock_json
            )
        except LocalModelUnavailableError as exc:
            error = str(exc)
        except CloudModelUnavailableError as exc:
            error = str(exc)

        prompt_tokens = approx_tokens(" ".join(m["content"] for m in outbound)) if not error else 0
        completion_tokens = approx_tokens(text) if not error else 0
        metering = (
            await billing.account_usage(db, user, model_name, prompt_tokens, completion_tokens)
            if not error
            else {"estimated_cost_cny": 0.0, "total_tokens": 0}
        )
        await write_audit(
            db,
            action_type="llm_call",
            status="error" if error else "ok",
            user=user,
            request={"query": requirement, "messages": outbound},
            response={"error": error} if error else {"draft": data or text},
            route_target=(
                "blocked_fail_closed" if error and route == "local_vllm" else route
            ),
            target_id=target_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=metering["total_tokens"],
            model_name=model_name,
            estimated_cost_cny=metering["estimated_cost_cny"],
            latency_ms=timer.ms,
        )
        await db.commit()
        return {
            "data": data,
            "text": text,
            "route": route,
            "reason": decision["reason"],
            "forced_local": decision["forced_local"],
            "pii_masked": pii_masked,
            "error": error,
        }


ai_gateway = AIGateway()
