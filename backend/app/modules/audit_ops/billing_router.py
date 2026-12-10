from __future__ import annotations

"""M3 计费管理后台 API：成本看板、模型单价配置、部门月度预算与 CSV 账单导出。

RBAC：GET 类 platform_admin / auditor 可读；PUT 类仅 platform_admin 可写
（审计员在 get_current_user 层已被全站非 GET 拦截，此处再按角色收紧一层）。
"""

import csv
import io
import re
import uuid
from typing import Any, Iterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import UserContext, require_roles
from app.core.response import AppError, ok
from app.db.models import AuditLog, DeptBudget, ModelPricing, Organization
from app.modules.ai_gateway import billing_service as billing

router = APIRouter(prefix="/api/v1/admin/billing", tags=["M3 计费与预算"])

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _valid_month(month: str | None) -> str:
    m = month or billing.current_month()
    if not _MONTH_RE.match(m):
        raise AppError("月份格式必须为 YYYY-MM", code=400, status_code=400)
    return m


def _f(v: Any) -> float:
    return float(v) if v is not None else 0.0


async def _org_names(db: AsyncSession) -> dict[uuid.UUID, Organization]:
    rows = (await db.execute(select(Organization))).scalars().all()
    return {o.id: o for o in rows}


async def _dept_usage_rows(
    db: AsyncSession, month: str, subsidiary_id: uuid.UUID | None
) -> list[dict]:
    """按部门聚合当月 llm_call 计量（audit_logs 为权威账本）。"""
    start, end = billing.month_range_utc(month)
    stmt = (
        select(
            AuditLog.dept_id,
            AuditLog.subsidiary_id,
            func.count().label("calls"),
            func.coalesce(func.sum(AuditLog.prompt_tokens), 0).label("pt"),
            func.coalesce(func.sum(AuditLog.completion_tokens), 0).label("ct"),
            func.coalesce(func.sum(AuditLog.total_tokens), 0).label("tt"),
            func.coalesce(func.sum(AuditLog.estimated_cost_cny), 0).label("cost"),
        )
        .where(
            AuditLog.action_type == "llm_call",
            AuditLog.status == "ok",
            AuditLog.created_at >= start,
            AuditLog.created_at < end,
        )
        .group_by(AuditLog.dept_id, AuditLog.subsidiary_id)
    )
    if subsidiary_id is not None:
        stmt = stmt.where(AuditLog.subsidiary_id == subsidiary_id)
    rows = (await db.execute(stmt)).all()

    budgets = {
        b.dept_id: b
        for b in (
            await db.execute(select(DeptBudget).where(DeptBudget.month == month))
        ).scalars().all()
    }
    orgs = await _org_names(db)

    out: list[dict] = []
    for dept_id, sub_id, calls, pt, ct, tt, cost in rows:
        budget = budgets.get(dept_id) if dept_id else None
        limit = _f(budget.budget_limit_cny) if budget else 0.0
        spend = _f(cost)
        usage_pct = round(spend / limit * 100, 2) if limit > 0 else None
        if budget and limit > 0:
            threshold = int(budget.alert_threshold_pct or 80)
            status = "exceeded" if (usage_pct or 0) >= 100 else ("alert" if (usage_pct or 0) >= threshold else "normal")
        else:
            status = "no_budget"
        dept_org = orgs.get(dept_id) if dept_id else None
        sub_org = orgs.get(sub_id) if sub_id else None
        out.append(
            {
                "subsidiary_id": str(sub_id) if sub_id else None,
                "subsidiary_name": sub_org.name if sub_org else ("集团总部" if not sub_id else "—"),
                "dept_id": str(dept_id) if dept_id else None,
                "dept_name": dept_org.name if dept_org else "未分配部门",
                "calls": int(calls),
                "prompt_tokens": int(pt),
                "completion_tokens": int(ct),
                "total_tokens": int(tt),
                "estimated_cost_cny": round(spend, 6),
                "budget_limit_cny": round(limit, 2),
                "usage_pct": usage_pct,
                "alert_threshold_pct": int(budget.alert_threshold_pct) if budget else 80,
                "is_hard_block": bool(budget.is_hard_block) if budget else False,
                "status": status,
            }
        )
    out.sort(key=lambda x: x["estimated_cost_cny"], reverse=True)
    return out


@router.get("/summary")
async def billing_summary(
    month: str | None = None,
    subsidiary_id: uuid.UUID | None = None,
    ctx: UserContext = Depends(require_roles("platform_admin", "auditor")),
    db: AsyncSession = Depends(get_db),
):
    m = _valid_month(month)
    start, end = billing.month_range_utc(m)

    base = select(
        func.count().label("calls"),
        func.coalesce(func.sum(AuditLog.prompt_tokens), 0),
        func.coalesce(func.sum(AuditLog.completion_tokens), 0),
        func.coalesce(func.sum(AuditLog.total_tokens), 0),
        func.coalesce(func.sum(AuditLog.estimated_cost_cny), 0),
        func.coalesce(func.sum(case((AuditLog.route_target == "local_vllm", 1), else_=0)), 0),
    ).where(
        AuditLog.action_type == "llm_call",
        AuditLog.status == "ok",
        AuditLog.created_at >= start,
        AuditLog.created_at < end,
    )
    if subsidiary_id is not None:
        base = base.where(AuditLog.subsidiary_id == subsidiary_id)
    totals = (await db.execute(base)).one()

    dept_rows = await _dept_usage_rows(db, m, subsidiary_id)
    alert_depts = [r for r in dept_rows if r["status"] == "alert"]
    exceeded_depts = [r for r in dept_rows if r["status"] == "exceeded"]

    model_stmt = (
        select(
            AuditLog.model_name,
            func.count(),
            func.coalesce(func.sum(AuditLog.total_tokens), 0),
            func.coalesce(func.sum(AuditLog.estimated_cost_cny), 0),
        )
        .where(
            AuditLog.action_type == "llm_call",
            AuditLog.status == "ok",
            AuditLog.created_at >= start,
            AuditLog.created_at < end,
        )
        .group_by(AuditLog.model_name)
        .order_by(func.sum(AuditLog.estimated_cost_cny).desc())
        .limit(10)
    )
    if subsidiary_id is not None:
        model_stmt = model_stmt.where(AuditLog.subsidiary_id == subsidiary_id)
    models = [
        {
            "model_name": name or "未知模型",
            "calls": int(calls),
            "total_tokens": int(tt),
            "estimated_cost_cny": round(_f(cost), 6),
        }
        for name, calls, tt, cost in (await db.execute(model_stmt)).all()
    ]

    trend_stmt = (
        select(
            func.to_char(AuditLog.created_at, "YYYY-MM-DD").label("day"),
            func.coalesce(func.sum(AuditLog.total_tokens), 0),
            func.coalesce(func.sum(AuditLog.estimated_cost_cny), 0),
        )
        .where(
            AuditLog.action_type == "llm_call",
            AuditLog.status == "ok",
            AuditLog.created_at >= start,
            AuditLog.created_at < end,
        )
        .group_by("day")
        .order_by("day")
    )
    if subsidiary_id is not None:
        trend_stmt = trend_stmt.where(AuditLog.subsidiary_id == subsidiary_id)
    trend = [
        {"date": day, "total_tokens": int(tt), "estimated_cost_cny": round(_f(cost), 6)}
        for day, tt, cost in (await db.execute(trend_stmt)).all()
    ]

    calls = int(totals[0])
    return ok(
        {
            "month": m,
            "total_calls": calls,
            "prompt_tokens": int(totals[1]),
            "completion_tokens": int(totals[2]),
            "total_tokens": int(totals[3]),
            "estimated_cost_cny": round(_f(totals[4]), 6),
            "local_free_ratio": round(int(totals[5]) / calls, 4) if calls else 0.0,
            "alert_dept_count": len(alert_depts) + len(exceeded_depts),
            "exceeded_dept_count": len(exceeded_depts),
            "departments": dept_rows,
            "models": models,
            "daily_trend": trend,
        }
    )


def _pricing_dict(p: ModelPricing) -> dict:
    return {
        "model_name": p.model_name,
        "provider": p.provider,
        "input_price_per_1k": _f(p.input_price_per_1k),
        "output_price_per_1k": _f(p.output_price_per_1k),
        "currency": p.currency,
        "is_active": p.is_active,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
    }


@router.get("/pricing")
async def list_pricing(
    ctx: UserContext = Depends(require_roles("platform_admin", "auditor")),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(select(ModelPricing).order_by(ModelPricing.provider, ModelPricing.model_name))
    ).scalars().all()
    return ok([_pricing_dict(p) for p in rows])


class PricingUpdate(BaseModel):
    input_price_per_1k: float = Field(ge=0)
    output_price_per_1k: float = Field(ge=0)
    provider: str = "local"
    is_active: bool = True


@router.put("/pricing/{model_name}")
async def update_pricing(
    model_name: str,
    body: PricingUpdate,
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    row = (
        await db.execute(select(ModelPricing).where(ModelPricing.model_name == model_name))
    ).scalar_one_or_none()
    if row:
        row.input_price_per_1k = body.input_price_per_1k
        row.output_price_per_1k = body.output_price_per_1k
        row.provider = body.provider
        row.is_active = body.is_active
    else:
        row = ModelPricing(
            model_name=model_name,
            provider=body.provider,
            input_price_per_1k=body.input_price_per_1k,
            output_price_per_1k=body.output_price_per_1k,
            is_active=body.is_active,
        )
        db.add(row)
    await db.commit()
    await billing.invalidate_pricing_cache(model_name)
    return ok(_pricing_dict(row), message="模型单价已更新")


@router.get("/budgets")
async def list_budgets(
    month: str | None = None,
    ctx: UserContext = Depends(require_roles("platform_admin", "auditor")),
    db: AsyncSession = Depends(get_db),
):
    m = _valid_month(month)
    rows = (
        await db.execute(
            select(DeptBudget).where(DeptBudget.month == m).order_by(DeptBudget.dept_id)
        )
    ).scalars().all()
    orgs = await _org_names(db)
    out = []
    for b in rows:
        spend_micro = await billing.get_dept_spend_micro(db, b.dept_id, m)
        limit = _f(b.budget_limit_cny)
        spend = spend_micro / billing.MICRO_PER_CNY
        usage = round(spend / limit * 100, 2) if limit > 0 else None
        sub_org = orgs.get(b.subsidiary_id) if b.subsidiary_id else None
        dept_org = orgs.get(b.dept_id)
        out.append(
            {
                "dept_id": str(b.dept_id),
                "dept_name": dept_org.name if dept_org else str(b.dept_id),
                "subsidiary_id": str(b.subsidiary_id) if b.subsidiary_id else None,
                "subsidiary_name": sub_org.name if sub_org else "集团总部",
                "month": b.month,
                "budget_limit_cny": round(limit, 2),
                "spend_cny": round(spend, 6),
                "usage_pct": usage,
                "alert_threshold_pct": int(b.alert_threshold_pct),
                "is_hard_block": bool(b.is_hard_block),
            }
        )
    return ok(out)


class BudgetUpsert(BaseModel):
    dept_id: uuid.UUID
    month: str
    budget_limit_cny: float = Field(ge=0)
    alert_threshold_pct: int = Field(default=80, ge=1, le=100)
    is_hard_block: bool = True


@router.put("/budgets")
async def upsert_budget(
    body: BudgetUpsert,
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    if not _MONTH_RE.match(body.month):
        raise AppError("月份格式必须为 YYYY-MM", code=400, status_code=400)
    dept = await db.get(Organization, body.dept_id)
    if not dept:
        raise AppError("部门不存在", code=404, status_code=404)

    row = (
        await db.execute(
            select(DeptBudget).where(DeptBudget.dept_id == body.dept_id, DeptBudget.month == body.month)
        )
    ).scalar_one_or_none()
    if row:
        row.subsidiary_id = dept.subsidiary_id
        row.budget_limit_cny = body.budget_limit_cny
        row.alert_threshold_pct = body.alert_threshold_pct
        row.is_hard_block = body.is_hard_block
    else:
        row = DeptBudget(
            subsidiary_id=dept.subsidiary_id,
            dept_id=body.dept_id,
            month=body.month,
            budget_limit_cny=body.budget_limit_cny,
            alert_threshold_pct=body.alert_threshold_pct,
            is_hard_block=body.is_hard_block,
        )
        db.add(row)
    await db.commit()

    # 修改预算后立即失效缓存，保证下次调用读到最新配置（并按需解除硬拦截）
    await billing.invalidate_budget_cache(body.dept_id, body.month)
    return ok({"dept_id": str(body.dept_id), "month": body.month}, message="部门预算已更新")


@router.get("/export.csv")
async def export_csv(
    month: str | None = None,
    subsidiary_id: uuid.UUID | None = None,
    ctx: UserContext = Depends(require_roles("platform_admin", "auditor")),
    db: AsyncSession = Depends(get_db),
):
    m = _valid_month(month)
    rows = await _dept_usage_rows(db, m, subsidiary_id)

    def _stream() -> Iterator[str]:
        buf = io.StringIO()
        buf.write("\ufeff")
        writer = csv.writer(buf)
        writer.writerow(
            ["月份", "子公司", "部门", "调用次数", "输入Token", "输出Token", "总Token", "估算费用(元)", "月度预算(元)", "预算使用率"]
        )
        yield buf.getvalue()
        for r in rows:
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(
                [
                    m,
                    r["subsidiary_name"],
                    r["dept_name"],
                    r["calls"],
                    r["prompt_tokens"],
                    r["completion_tokens"],
                    r["total_tokens"],
                    f"{r['estimated_cost_cny']:.6f}",
                    f"{r['budget_limit_cny']:.2f}" if r["budget_limit_cny"] > 0 else "",
                    f"{r['usage_pct']:.1f}%" if r["usage_pct"] is not None else "",
                ]
            )
            yield buf.getvalue()

    return StreamingResponse(
        _stream(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="billing_{m}.csv"'},
    )
