from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import UserContext, get_current_user
from app.core.response import AppError, ok
from app.db.models import DETask, InAppNotification, KnowledgeGap, MarketplaceItem
from app.modules.digital_employee.service import resume_task

router = APIRouter(prefix="/api/v1/inbox", tags=["M6 站内待办审批中心"])


class HandleBody(BaseModel):
    action: str = "approved"
    comment: str = ""


@router.get("")
async def list_inbox(
    status: str | None = None,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(InAppNotification).where(InAppNotification.recipient_id == ctx.id)
    if status:
        stmt = stmt.where(InAppNotification.status == status)
    rows = (
        await db.execute(stmt.order_by(InAppNotification.created_at.desc()).limit(200))
    ).scalars().all()

    # 过滤关联对象已不存在/已终结的陈旧通知，避免待办中心出现“空审批”幽灵条目
    mr_refs = {n.ref_id for n in rows if n.category == "market_review"}
    gap_refs = {n.ref_id for n in rows if n.category == "gap_assigned"}
    de_refs = {n.ref_id for n in rows if n.category == "de_approval"}
    mr_all: set = set()
    mr_pending: set = set()
    if mr_refs:
        items = (
            await db.execute(select(MarketplaceItem.id, MarketplaceItem.status).where(MarketplaceItem.id.in_(mr_refs)))
        ).all()
        mr_all = {i for i, _ in items}
        mr_pending = {i for i, st in items if st == "pending_review"}
    gap_all: set = set()
    gap_open: set = set()
    if gap_refs:
        gaps = (
            await db.execute(select(KnowledgeGap.id, KnowledgeGap.status).where(KnowledgeGap.id.in_(gap_refs)))
        ).all()
        gap_all = {g for g, _ in gaps}
        gap_open = {g for g, st in gaps if st == "open"}
    de_all: set = set()
    de_wait: set = set()
    if de_refs:
        tasks = (
            await db.execute(select(DETask.id, DETask.status).where(DETask.id.in_(de_refs)))
        ).all()
        de_all = {t for t, _ in tasks}
        de_wait = {t for t, st in tasks if st == "waiting_human"}

    def _keep(n: InAppNotification) -> bool:
        if n.category == "market_review":
            return n.ref_id in mr_all and (n.status == "handled" or n.ref_id in mr_pending)
        if n.category == "gap_assigned":
            return n.ref_id in gap_all and (n.status == "handled" or n.ref_id in gap_open)
        if n.category == "de_approval":
            return n.ref_id in de_all and (n.status == "handled" or n.ref_id in de_wait)
        return True

    rows = [n for n in rows if _keep(n)]
    return ok(
        [
            {
                "id": str(n.id),
                "category": n.category,
                "ref_id": str(n.ref_id),
                "title": n.title,
                "payload": n.payload,
                "status": n.status,
                "created_at": n.created_at.isoformat(),
            }
            for n in rows
        ]
    )


@router.get("/unread-count")
async def unread_count(
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """轻量未读数：仅统计关联对象当前确实待处理的通知 + 未读结果通知。"""
    # 通用类别直接按通知状态统计（下载审批等无外部生命周期）
    validated = ("market_review", "gap_assigned", "de_approval")
    rows = (
        await db.execute(
            select(InAppNotification.category, func.count(InAppNotification.id))
            .where(
                InAppNotification.recipient_id == ctx.id,
                InAppNotification.status != "handled",
                InAppNotification.category.notin_(validated),
                InAppNotification.category != "market_result",
            )
            .group_by(InAppNotification.category)
        )
    ).all()
    by_category = {str(cat): int(cnt) for cat, cnt in rows}

    # 市场上架审批：关联申请必须仍处于待审
    mr = (
        await db.execute(
            select(func.count(InAppNotification.id))
            .join(MarketplaceItem, MarketplaceItem.id == InAppNotification.ref_id)
            .where(
                InAppNotification.recipient_id == ctx.id,
                InAppNotification.category == "market_review",
                InAppNotification.status != "handled",
                MarketplaceItem.status == "pending_review",
            )
        )
    ).scalar() or 0
    if mr:
        by_category["market_review"] = int(mr)

    # 知识缺口派单：关联缺口必须仍为 open
    ga = (
        await db.execute(
            select(func.count(InAppNotification.id))
            .join(KnowledgeGap, KnowledgeGap.id == InAppNotification.ref_id)
            .where(
                InAppNotification.recipient_id == ctx.id,
                InAppNotification.category == "gap_assigned",
                InAppNotification.status != "handled",
                KnowledgeGap.status == "open",
            )
        )
    ).scalar() or 0
    if ga:
        by_category["gap_assigned"] = int(ga)

    # 数字员工断点审批：任务必须仍处于等待人工
    da = (
        await db.execute(
            select(func.count(InAppNotification.id))
            .join(DETask, DETask.id == InAppNotification.ref_id)
            .where(
                InAppNotification.recipient_id == ctx.id,
                InAppNotification.category == "de_approval",
                InAppNotification.status != "handled",
                DETask.status == "waiting_human",
            )
        )
    ).scalar() or 0
    if da:
        by_category["de_approval"] = int(da)

    # 审批结果通知：只统计未读，并按结论拆分（前端区分绿色通过 / 红色驳回样式）
    result_payloads = (
        await db.execute(
            select(InAppNotification.payload).where(
                InAppNotification.recipient_id == ctx.id,
                InAppNotification.category == "market_result",
                InAppNotification.status == "unread",
            )
        )
    ).scalars().all()
    approved = sum(1 for p in result_payloads if (p or {}).get("decision") == "approved")
    rejected = sum(1 for p in result_payloads if (p or {}).get("decision") == "rejected")
    market_result = len(result_payloads)
    if market_result:
        by_category["market_result"] = market_result

    total = sum(by_category.values())
    return ok(
        {
            "total": total,
            "by_category": by_category,
            "market_review": by_category.get("market_review", 0),
            "de_approval": by_category.get("de_approval", 0),
            "market_result": market_result,
            "market_result_approved": approved,
            "market_result_rejected": rejected,
        }
    )


@router.post("/{notification_id}/read")
async def mark_read(
    notification_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    n = await db.get(InAppNotification, notification_id)
    if not n or n.recipient_id != ctx.id:
        raise AppError("待办不存在", code=404, status_code=404)
    if n.status == "unread":
        n.status = "read"
        await db.commit()
    return ok({"notification_id": str(n.id), "status": n.status})


@router.post("/{notification_id}/handle")
async def handle(
    notification_id: uuid.UUID,
    body: HandleBody,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    n = await db.get(InAppNotification, notification_id)
    if not n or n.recipient_id != ctx.id:
        raise AppError("待办不存在", code=404, status_code=404)
    result: dict = {"notification_id": str(n.id), "status": "handled"}

    if n.category == "de_approval":
        task = await db.get(DETask, n.ref_id)
        if not task:
            raise AppError("关联任务不存在", code=404, status_code=404)
        if task.status != "waiting_human":
            raise AppError("关联任务已处理", code=400, status_code=400)
        task = await resume_task(
            db, task, {"decision": body.action, "comment": body.comment}, ctx.id
        )
        result["task_status"] = task.status
        result["output_result"] = task.output_result

    n.status = "handled"
    db.add(n)
    await db.commit()
    return ok(result, message="已处理")
