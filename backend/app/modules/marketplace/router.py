from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import UserContext, get_current_user, require_roles
from app.core.response import AppError, ok
from app.db.models import Agent, AgentVersion, InAppNotification, MarketplaceItem, MarketplaceReview, MarketFeedback, Subscription, User

router = APIRouter(prefix="/api/v1/market", tags=["M7 内部能力市场"])

STAGES = {"single_dept": ["dept_admin"], "three_tier": ["it_tech", "security", "business"]}


class ItemCreate(BaseModel):
    item_type: str = "app"
    ref_id: uuid.UUID
    title: str
    summary: str
    version: str = "1.0.0"
    visibility: str = "dept"


class ReviewDecision(BaseModel):
    decision: str = "approved"
    comment: str = ""
    stage: str | None = None


class FeedbackBody(BaseModel):
    rating: int  # 1-5 星
    comment: str = ""


def _item_dict(item: MarketplaceItem, owner_name: str | None = None) -> dict:
    return {
        "id": str(item.id),
        "item_type": item.item_type,
        "ref_id": str(item.ref_id),
        "version": item.version,
        "title": item.title,
        "summary": item.summary,
        "visibility": item.visibility,
        "review_level": item.review_level,
        "status": item.status,
        "sample_test_passed": item.sample_test_passed,
        "owner_id": str(item.owner_id),
        "owner_name": owner_name,
        "created_at": item.created_at.isoformat(),
    }


@router.get("/items")
async def list_items(
    status: str | None = None,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(MarketplaceItem).order_by(MarketplaceItem.created_at.desc())
    if ctx.role not in ("platform_admin", "dept_admin"):
        if status in (None, "published"):
            stmt = stmt.where(MarketplaceItem.status == "published")
        else:
            stmt = stmt.where(MarketplaceItem.owner_id == ctx.id)
    elif status and status != "all":
        stmt = stmt.where(MarketplaceItem.status == status)
    items = (await db.execute(stmt)).scalars().all()
    owners = {str(u.id): u.name for u in (await db.execute(select(User))).scalars().all()}
    return ok([_item_dict(i, owners.get(str(i.owner_id))) for i in items])


@router.post("/items")
async def submit_item(
    body: ItemCreate,
    ctx: UserContext = Depends(require_roles("platform_admin", "developer", "dept_admin")),
    db: AsyncSession = Depends(get_db),
):
    agent = await db.get(Agent, body.ref_id)
    if not agent:
        raise AppError("引用对象不存在（目前支持智能体上架）", code=404, status_code=404)
    if agent.status != "published":
        raise AppError("示例试跑未通过：请先发布智能体并完成试跑", code=400, status_code=400)

    version = (
        await db.execute(
            select(AgentVersion)
            .where(AgentVersion.agent_id == agent.id)
            .order_by(AgentVersion.version_no.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    needs_three_tier = bool(
        (version and (version.has_custom_code or len(version.mounted_tool_ids) > 0
                      or version.max_classification != "public"))
        or body.visibility != "dept"
    )
    review_level = "three_tier" if needs_three_tier else "single_dept"

    item = MarketplaceItem(
        item_type=body.item_type,
        ref_id=body.ref_id,
        version=body.version,
        title=body.title,
        summary=body.summary,
        visibility=body.visibility,
        review_level=review_level,
        status="pending_review",
        sample_test_passed=True,
        owner_id=ctx.id,
    )
    db.add(item)
    await db.flush()

    reviewers = (
        await db.execute(select(User).where(User.role == "platform_admin", User.is_active.is_(True)))
    ).scalars().all()
    for r in reviewers:
        db.add(
            InAppNotification(
                recipient_id=r.id,
                category="market_review",
                ref_id=item.id,
                title=f"市场上架审批：{item.title}（{review_level}）",
                payload={"item_id": str(item.id), "review_level": review_level},
            )
        )
    await db.commit()
    return ok(_item_dict(item), message=f"已提交，审批级别：{review_level}")


@router.post("/reviews/{item_id}/decision")
async def review_decision(
    item_id: uuid.UUID,
    body: ReviewDecision,
    ctx: UserContext = Depends(require_roles("platform_admin", "dept_admin")),
    db: AsyncSession = Depends(get_db),
):
    item = await db.get(MarketplaceItem, item_id)
    if not item:
        raise AppError("上架申请不存在", code=404, status_code=404)
    if item.status != "pending_review":
        raise AppError("该申请不在待审状态", code=400, status_code=400)

    stages = STAGES[item.review_level]
    done = (
        await db.execute(select(MarketplaceReview).where(MarketplaceReview.item_id == item.id))
    ).scalars().all()
    approved_count = len([r for r in done if r.decision == "approved"])
    stage = body.stage or stages[min(approved_count, len(stages) - 1)]

    db.add(
        MarketplaceReview(
            item_id=item.id,
            stage=stage,
            reviewer_id=ctx.id,
            decision=body.decision,
            comment=body.comment,
        )
    )
    if body.decision == "rejected":
        item.status = "rejected"
    else:
        if approved_count + 1 >= len(stages):
            item.status = "published"
        else:
            item.status = "pending_review"
    # 同步待办状态：终态关闭全部审批人的该条消息，中间态仅关闭当前审批人的
    notify_where = [
        InAppNotification.category == "market_review",
        InAppNotification.ref_id == item.id,
        InAppNotification.status != "handled",
    ]
    if item.status in ("published", "rejected"):
        await db.execute(update(InAppNotification).where(*notify_where).values(status="handled"))
    else:
        await db.execute(
            update(InAppNotification)
            .where(*notify_where, InAppNotification.recipient_id == ctx.id)
            .values(status="handled")
        )
    # 审批结果通知提交方（仅终态，避免三级评审中间态打扰提交人）
    if item.status in ("published", "rejected"):
        approved_final = item.status == "published"
        db.add(
            InAppNotification(
                recipient_id=item.owner_id,
                category="market_result",
                ref_id=item.id,
                title=(
                    f"【审批通过】智能体《{item.title}》已成功上架"
                    if approved_final
                    else f"【审批驳回】智能体《{item.title}》发布申请未通过"
                ),
                payload={
                    "item_id": str(item.id),
                    "title": item.title,
                    "decision": "approved" if approved_final else "rejected",
                    "comment": body.comment,
                    "reviewer_name": ctx.name,
                    "reviewed_at": datetime.now(timezone.utc).isoformat(),
                },
                status="unread",
            )
        )
    await db.commit()
    return ok(
        {
            "item_id": str(item.id),
            "status": item.status,
            "stage": stage,
            "approved_count": approved_count + (1 if body.decision == "approved" else 0),
            "required_stages": len(stages),
        }
    )


@router.post("/items/{item_id}/subscribe")
async def subscribe(
    item_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    item = await db.get(MarketplaceItem, item_id)
    if not item or item.status != "published":
        raise AppError("该能力尚未上架，无法订阅", code=400, status_code=400)
    exists = (
        await db.execute(
            select(Subscription).where(
                Subscription.item_id == item.id,
                Subscription.subscriber_type == "user",
                Subscription.subscriber_id == ctx.id,
            )
        )
    ).scalar_one_or_none()
    if exists:
        return ok({"item_id": str(item.id), "status": "already_subscribed"}, message="已订阅")
    db.add(
        Subscription(
            item_id=item.id,
            subscriber_type="user",
            subscriber_id=ctx.id,
            pinned_version=item.version,
        )
    )
    await db.commit()
    return ok({"item_id": str(item.id), "status": "active"}, message="订阅成功")


@router.get("/subscriptions")
async def my_subscriptions(
    ctx: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    subs = (
        await db.execute(
            select(Subscription).where(
                Subscription.subscriber_type == "user", Subscription.subscriber_id == ctx.id
            )
        )
    ).scalars().all()
    items = {str(i.id): i for i in (await db.execute(select(MarketplaceItem))).scalars().all()}
    return ok(
        [
            {
                "id": str(s.id),
                "item_id": str(s.item_id),
                "title": items[str(s.item_id)].title if str(s.item_id) in items else "—",
                "pinned_version": s.pinned_version,
                "status": s.status,
            }
            for s in subs
        ]
    )


# ==================== L-08a 市场评价（MK-09）====================


@router.post("/items/{item_id}/feedback")
async def submit_feedback(
    item_id: uuid.UUID,
    body: FeedbackBody,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """使用者评价：1-5 星 + 评论；仅已上架能力可评，每人每能力一条（可更新）。"""
    item = await db.get(MarketplaceItem, item_id)
    if not item or item.status != "published":
        raise AppError("仅已上架能力可评价", code=400, status_code=400)
    if not 1 <= body.rating <= 5:
        raise AppError("评分须为 1-5 星", code=400, status_code=400)
    existing = (
        await db.execute(
            select(MarketFeedback).where(
                MarketFeedback.item_id == item_id, MarketFeedback.user_id == ctx.id
            )
        )
    ).scalar_one_or_none()
    if existing:
        existing.rating = body.rating
        existing.comment = body.comment or None
        msg = "评价已更新"
    else:
        db.add(
            MarketFeedback(
                item_id=item_id, user_id=ctx.id, rating=body.rating, comment=body.comment or None
            )
        )
        msg = "评价已提交"
    await db.commit()
    return ok({"item_id": str(item_id), "rating": body.rating}, message=msg)


@router.get("/items/{item_id}/feedback")
async def list_feedback(
    item_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """评价列表 + 均分与分布（详情页展示）。"""
    rows = (
        await db.execute(
            select(MarketFeedback)
            .where(MarketFeedback.item_id == item_id)
            .order_by(MarketFeedback.created_at.desc())
        )
    ).scalars().all()
    users = {
        str(u.id): u.name
        for u in (
            await db.execute(select(User).where(User.id.in_([r.user_id for r in rows] or [uuid.UUID(int=0)])))
        ).scalars()
    }
    dist = {str(k): 0 for k in range(1, 6)}
    for r in rows:
        dist[str(r.rating)] = dist.get(str(r.rating), 0) + 1
    avg = round(sum(r.rating for r in rows) / len(rows), 2) if rows else 0
    return ok(
        {
            "average_rating": avg,
            "count": len(rows),
            "distribution": dist,
            "reviews": [
                {
                    "id": str(r.id),
                    "user_name": users.get(str(r.user_id), "匿名用户"),
                    "rating": r.rating,
                    "comment": r.comment,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ],
        }
    )
