from __future__ import annotations

"""M3 计费服务：Token 计量、费用估算、Redis 部门月度预算管控与 80% 预警。

口径约定：
- Redis 已消耗费用用「微元」整数存储（1 元 = 1,000,000 微元），INCRBY 原子累加，杜绝浮点漂移；
- model_pricing / dept_budgets 均为 Cache-Aside 短缓存（TTL 10 分钟），管理端修改时主动失效；
- Redis 不可用时打告警日志并回退 PostgreSQL 当月聚合值，绝不阻断主业务链路。
"""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import UserContext
from app.core.redis import get_redis
from app.core.response import AppError
from app.db.models import AuditLog, DeptBudget, InAppNotification, ModelPricing, Organization, User

MICRO_PER_CNY = 1_000_000
SPEND_TTL_SEC = 45 * 24 * 3600  # 45 天
CACHE_TTL_SEC = 600  # 10 分钟
ALERT_DEDUP_TTL = 3888000  # 45 天：确保同一部门同一自然月只发一次预警

_NEGATIVE = "__none__"  # 负缓存标记：未配置预算 / 未登记单价


def current_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def month_range_utc(month: str) -> tuple[datetime, datetime]:
    """YYYY-MM -> [当月起止 UTC 时间)，用于 PostgreSQL 聚合过滤。"""
    y, m = int(month[:4]), int(month[5:7])
    start = datetime(y, m, 1, tzinfo=timezone.utc)
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    return start, datetime(ny, nm, 1, tzinfo=timezone.utc)


def spend_key(dept_id, month: str) -> str:
    return f"billing:dept_spend:{dept_id}:{month}"


def budget_cache_key(dept_id, month: str) -> str:
    return f"billing:dept_budget:{dept_id}:{month}"


def pricing_cache_key(model_name: str) -> str:
    return f"billing:pricing:{model_name}"


def alert_key(dept_id, month: str) -> str:
    return f"billing:alert_sent:{dept_id}:{month}"


async def get_dept_budget(db: AsyncSession, dept_id: uuid.UUID, month: str) -> DeptBudget | None:
    """Cache-Aside 读取部门月度预算；负缓存避免无预算部门反复穿透 PG。"""
    r = get_redis()
    key = budget_cache_key(dept_id, month)
    if r is not None:
        try:
            cached = await r.get(key)
            if cached is not None:
                if cached == _NEGATIVE:
                    return None
                bid = uuid.UUID(cached)
                return await db.get(DeptBudget, bid)
        except Exception as exc:  # noqa: BLE001
            print(f"[billing] Redis 读取预算缓存失败，回退 PG：{exc}")

    budget = (
        await db.execute(select(DeptBudget).where(DeptBudget.dept_id == dept_id, DeptBudget.month == month))
    ).scalar_one_or_none()
    if r is not None:
        try:
            await r.set(key, str(budget.id) if budget else _NEGATIVE, ex=CACHE_TTL_SEC)
        except Exception as exc:  # noqa: BLE001
            print(f"[billing] Redis 写入预算缓存失败：{exc}")
    return budget


async def get_model_pricing(db: AsyncSession, model_name: str) -> dict | None:
    """Cache-Aside 读取模型单价；未知模型返回 None（按 0 元计费，不阻断）。"""
    r = get_redis()
    key = pricing_cache_key(model_name)
    if r is not None:
        try:
            cached = await r.get(key)
            if cached is not None:
                if cached == _NEGATIVE:
                    return None
                in_p, out_p = cached.split("|")
                return {"input": Decimal(in_p), "output": Decimal(out_p)}
        except Exception as exc:  # noqa: BLE001
            print(f"[billing] Redis 读取单价缓存失败，回退 PG：{exc}")

    row = (
        await db.execute(
            select(ModelPricing)
            .where(ModelPricing.model_name == model_name, ModelPricing.is_active.is_(True))
        )
    ).scalar_one_or_none()
    pricing = (
        {"input": Decimal(row.input_price_per_1k), "output": Decimal(row.output_price_per_1k)}
        if row
        else None
    )
    if r is not None:
        try:
            if pricing:
                await r.set(
                    key, f"{pricing['input']}|{pricing['output']}", ex=CACHE_TTL_SEC
                )
            else:
                await r.set(key, _NEGATIVE, ex=CACHE_TTL_SEC)
        except Exception as exc:  # noqa: BLE001
            print(f"[billing] Redis 写入单价缓存失败：{exc}")
    return pricing


async def get_dept_spend_micro(db: AsyncSession, dept_id: uuid.UUID, month: str) -> int:
    """当月已消耗微元：Redis 优先，不可用或未命中时回退 PG 聚合。"""
    r = get_redis()
    if r is not None:
        try:
            raw = await r.get(spend_key(dept_id, month))
            if raw is not None:
                return int(raw)
        except Exception as exc:  # noqa: BLE001
            print(f"[billing] Redis 读取部门消耗失败，回退 PG 聚合：{exc}")

    start, end = month_range_utc(month)
    total = (
        await db.execute(
            select(func.coalesce(func.sum(AuditLog.estimated_cost_cny), 0)).where(
                AuditLog.dept_id == dept_id,
                AuditLog.action_type == "llm_call",
                AuditLog.created_at >= start,
                AuditLog.created_at < end,
            )
        )
    ).scalar_one()
    return int((Decimal(total) * MICRO_PER_CNY).to_integral_value())


def estimate_cost_cny(pricing: dict | None, prompt_tokens: int, completion_tokens: int) -> Decimal:
    if not pricing:
        return Decimal(0)
    cost = (
        Decimal(prompt_tokens) / Decimal(1000) * pricing["input"]
        + Decimal(completion_tokens) / Decimal(1000) * pricing["output"]
    )
    return cost.quantize(Decimal("0.000001"))


async def precheck_budget(
    db: AsyncSession,
    user: UserContext,
    *,
    action_type: str = "llm_call",
    target_id: str | None = None,
) -> None:
    """调用前预算校验：硬拦截开启且已消耗 >= 100% 时拒绝（429 / BUDGET_EXCEEDED）并落拦截审计。"""
    if user.dept_id is None:
        return
    month = current_month()
    budget = await get_dept_budget(db, user.dept_id, month)
    if budget is None or Decimal(budget.budget_limit_cny) <= 0 or not budget.is_hard_block:
        return
    spend_micro = await get_dept_spend_micro(db, user.dept_id, month)
    limit_micro = int(Decimal(budget.budget_limit_cny) * MICRO_PER_CNY)
    if spend_micro < limit_micro:
        return

    from app.core.audit import write_audit  # 延迟导入避免循环依赖

    await write_audit(
        db,
        action_type=action_type,
        status="blocked_budget",
        user=user,
        request={"error": "BUDGET_EXCEEDED"},
        response={
            "error": "BUDGET_EXCEEDED",
            "month": month,
            "spend_cny": round(spend_micro / MICRO_PER_CNY, 2),
            "budget_limit_cny": float(budget.budget_limit_cny),
        },
        route_target="blocked_budget",
        target_id=target_id,
    )
    await db.commit()
    raise AppError(
        "所属部门本月 AI 预算已用尽，请联系管理员调整",
        code="BUDGET_EXCEEDED",
        status_code=429,
    )


async def _send_budget_alert(
    db: AsyncSession, dept_id: uuid.UUID, month: str, pct: int
) -> None:
    """80% 预警站内通知（发给全部平台管理员），SET NX 保证同部门同自然月仅一次。"""
    r = get_redis()
    if r is not None:
        try:
            acquired = await r.set(alert_key(dept_id, month), "1", nx=True, ex=ALERT_DEDUP_TTL)
            if not acquired:
                return
        except Exception as exc:  # noqa: BLE001
            print(f"[billing] Redis 预警去重锁失败，本次跳过预警发送：{exc}")
            return
    else:
        return

    dept = await db.get(Organization, dept_id)
    dept_name = dept.name if dept else str(dept_id)
    admins = (
        await db.execute(select(User).where(User.role == "platform_admin", User.is_active.is_(True)))
    ).scalars().all()
    for admin in admins:
        db.add(
            InAppNotification(
                recipient_id=admin.id,
                category="budget_alert",
                ref_id=dept_id,
                title=f"【预算预警】「{dept_name}」本月 AI 消耗已达 {pct}%",
                payload={
                    "dept_id": str(dept_id),
                    "dept_name": dept_name,
                    "month": month,
                    "usage_pct": pct,
                },
            )
        )


async def account_usage(
    db: AsyncSession,
    user: UserContext,
    model_name: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> dict:
    """调用后计量入账：算费用 -> Redis INCRBY -> 80% 预警（去重）。

    返回 {estimated_cost_cny, total_tokens}，供审计与 summary 事件复用。
    Redis 故障仅告警，不抛异常（audit_logs 仍是完整兜底账本）。
    """
    pricing = await get_model_pricing(db, model_name)
    cost = estimate_cost_cny(pricing, prompt_tokens, completion_tokens)
    total_tokens = int(prompt_tokens) + int(completion_tokens)
    result = {"estimated_cost_cny": float(cost), "total_tokens": total_tokens}

    if user.dept_id is None or cost <= 0:
        return result

    month = current_month()
    cost_micro = int((cost * MICRO_PER_CNY).to_integral_value())
    if cost_micro <= 0:
        return result

    r = get_redis()
    if r is not None:
        try:
            key = spend_key(user.dept_id, month)
            new_spend = await r.incrby(key, cost_micro)
            if await r.ttl(key) < 0:  # 首次写入补 45 天 TTL
                await r.expire(key, SPEND_TTL_SEC)

            budget = await get_dept_budget(db, user.dept_id, month)
            if budget is not None and Decimal(budget.budget_limit_cny) > 0:
                limit_micro = int(Decimal(budget.budget_limit_cny) * MICRO_PER_CNY)
                pct = int(new_spend * 100 / limit_micro)
                if pct >= int(budget.alert_threshold_pct or 80):
                    await _send_budget_alert(db, user.dept_id, month, pct)
        except Exception as exc:  # noqa: BLE001
            print(f"[billing] Redis 计量入账失败（audit_logs 已兜底）：{exc}")

    return result


async def invalidate_budget_cache(dept_id: uuid.UUID, month: str) -> None:
    """仅失效预算配置缓存；消耗累加键是账本，绝不能随配置变更清零。"""
    r = get_redis()
    if r is None:
        return
    try:
        await r.delete(budget_cache_key(dept_id, month))
    except Exception as exc:  # noqa: BLE001
        print(f"[billing] Redis 预算缓存失效失败：{exc}")


async def invalidate_pricing_cache(model_name: str) -> None:
    r = get_redis()
    if r is None:
        return
    try:
        await r.delete(pricing_cache_key(model_name))
    except Exception as exc:  # noqa: BLE001
        print(f"[billing] Redis 单价缓存失效失败：{exc}")


async def clear_month_metering(dept_id: uuid.UUID, month: str) -> None:
    """测试/运维辅助：清空指定部门当月消耗与预警去重锁。"""
    r = get_redis()
    if r is None:
        return
    try:
        await r.delete(spend_key(dept_id, month), alert_key(dept_id, month), budget_cache_key(dept_id, month))
    except Exception as exc:  # noqa: BLE001
        print(f"[billing] Redis 清理计量数据失败：{exc}")


async def delete_dept_budgets(db: AsyncSession, dept_id: uuid.UUID, month: str) -> None:
    await db.execute(delete(DeptBudget).where(DeptBudget.dept_id == dept_id, DeptBudget.month == month))
    await db.commit()
    await clear_month_metering(dept_id, month)
