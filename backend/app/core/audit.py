from __future__ import annotations

import time
import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import UserContext
from app.core.pii_masker import mask_obj
from app.core.response import new_trace_id
from app.db.models import AuditLog


async def write_audit(
    db: AsyncSession,
    *,
    action_type: str,
    status: str = "ok",
    user: UserContext | None = None,
    request: dict | None = None,
    response: dict | None = None,
    route_target: str | None = None,
    target_id: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    model_name: str | None = None,
    estimated_cost_cny: float | Decimal | None = None,
    latency_ms: int = 0,
    trace_id: str | None = None,
    subsidiary_id: uuid.UUID | None = None,
    dept_id: uuid.UUID | None = None,
) -> str:
    tid = trace_id or new_trace_id()
    db.add(
        AuditLog(
            trace_id=tid,
            user_id=user.id if user else None,
            subsidiary_id=subsidiary_id if subsidiary_id is not None else (user.subsidiary_id if user else None),
            dept_id=dept_id if dept_id is not None else (user.dept_id if user else None),
            action_type=action_type,
            target_id=target_id,
            route_target=route_target,
            masked_request=mask_obj(request),
            masked_response=mask_obj(response),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens or (int(prompt_tokens) + int(completion_tokens)),
            model_name=model_name,
            estimated_cost_cny=estimated_cost_cny if estimated_cost_cny is not None else 0,
            latency_ms=latency_ms,
            status=status,
        )
    )
    return tid


class Timer:
    def __init__(self) -> None:
        self.start = time.perf_counter()

    @property
    def ms(self) -> int:
        return int((time.perf_counter() - self.start) * 1000)
