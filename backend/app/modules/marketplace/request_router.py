"""市场需求闭环：新智能体需求心愿单 + 智能体反馈 + 员工 +1 附议。

通知原则（严格遵守）：新需求不群发待办，只在点名/直达/结单时推送——
- agent_feedback 提交 → 仅通知目标智能体作者；
- new_agent 提交 → 不通知任何人；
- 管理员指派 → 仅通知被指派开发者；
- 结单（resolved/rejected）→ 仅通知原提交人。
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.database import get_db
from app.core.deps import UserContext, get_current_user, require_roles
from app.core.response import AppError, ok
from app.db.models import Agent, AgentRequest, AgentRequestVote, InAppNotification, Organization, User

router = APIRouter(tags=["M7 需求与反馈闭环"])

STUDIO_ROLES = ("platform_admin", "dept_admin", "developer", "auditor")
WRITE_ROLES = ("platform_admin", "developer")


class RequestCreate(BaseModel):
    request_type: str = "new_agent"  # new_agent | agent_feedback
    title: str = Field(min_length=2, max_length=120)
    description: str = ""
    scope: str = "subsidiary"  # subsidiary | group，仅新需求生效
    target_agent_id: uuid.UUID | None = None


class VoteBody(BaseModel):
    pass


class StatusUpdate(BaseModel):
    status: str  # resolved | rejected
    reply_note: str = ""


class AssignBody(BaseModel):
    assignee_id: uuid.UUID


def _request_dict(r: AgentRequest, *, has_voted: bool, names: dict, agent_names: dict) -> dict:
    return {
        "id": str(r.id),
        "request_type": r.request_type,
        "title": r.title,
        "description": r.description,
        "scope": r.scope,
        "subsidiary_id": str(r.subsidiary_id) if r.subsidiary_id else None,
        "subsidiary_name": names.get("sub", "—"),
        "submitter_id": str(r.submitter_id),
        "submitter_name": names.get("submitter", "—"),
        "submitter_dept": names.get("dept", "—"),
        "target_agent_id": str(r.target_agent_id) if r.target_agent_id else None,
        "target_agent_name": agent_names.get(str(r.target_agent_id)) if r.target_agent_id else None,
        "assignee_id": str(r.assignee_id) if r.assignee_id else None,
        "assignee_name": names.get("assignee"),
        "status": r.status,
        "reply_note": r.reply_note,
        "vote_count": r.vote_count,
        "has_voted": has_voted,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


async def _enrich(db: AsyncSession, rows: list[AgentRequest], user_id: uuid.UUID) -> list[dict]:
    """批量补齐提交人/负责人/组织名称与当前用户投票态。"""
    user_ids = {r.submitter_id for r in rows} | {r.assignee_id for r in rows if r.assignee_id}
    sub_ids = {r.subsidiary_id for r in rows if r.subsidiary_id}
    agent_ids = {r.target_agent_id for r in rows if r.target_agent_id}
    req_ids = [r.id for r in rows]
    users = {
        str(u.id): u
        for u in (
            await db.execute(select(User).where(User.id.in_(list(user_ids) or [uuid.UUID(int=0)])))
        ).scalars()
    }
    orgs = {
        str(o.id): o.name
        for o in (
            await db.execute(select(Organization).where(Organization.id.in_(list(sub_ids) or [uuid.UUID(int=0)])))
        ).scalars()
    }
    agents = {
        str(a.id): a.name
        for a in (
            await db.execute(select(Agent).where(Agent.id.in_(list(agent_ids) or [uuid.UUID(int=0)])))
        ).scalars()
    }
    voted = {
        str(v.request_id)
        for v in (
            await db.execute(
                select(AgentRequestVote).where(
                    AgentRequestVote.request_id.in_(req_ids or [uuid.UUID(int=0)]),
                    AgentRequestVote.user_id == user_id,
                )
            )
        ).scalars()
    }
    result = []
    for r in rows:
        submitter = users.get(str(r.submitter_id))
        dept_name = "—"
        if submitter and submitter.dept_id:
            dept = await db.get(Organization, submitter.dept_id)
            dept_name = dept.name if dept else "—"
        result.append(
            _request_dict(
                r,
                has_voted=str(r.id) in voted,
                names={
                    "submitter": submitter.name if submitter else "—",
                    "dept": dept_name,
                    "sub": orgs.get(str(r.subsidiary_id), "集团总部") if r.subsidiary_id else "集团总部",
                    "assignee": users[str(r.assignee_id)].name if r.assignee_id and str(r.assignee_id) in users else None,
                },
                agent_names=agents,
            )
        )
    return result


def _visible_filter(ctx: UserContext):
    """组织可见性：本子公司 OR 集团级。"""
    return or_(
        AgentRequest.scope == "group",
        AgentRequest.subsidiary_id == (ctx.subsidiary_id if ctx.subsidiary_id else uuid.UUID(int=0)),
    )


# ==================== 员工端 / 市场 ====================


@router.post("/api/v1/market/requests")
async def create_request(
    body: RequestCreate,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """提交新智能体需求（心愿单）或对已有智能体的反馈建议。"""
    if body.request_type not in ("new_agent", "agent_feedback"):
        raise AppError("request_type 仅支持 new_agent / agent_feedback", code=400, status_code=400)

    target = None
    if body.request_type == "agent_feedback":
        if not body.target_agent_id:
            raise AppError("反馈必须指定目标智能体", code=400, status_code=400)
        target = await db.get(Agent, body.target_agent_id)
        if not target or target.status not in ("published", "draft"):
            raise AppError("目标智能体不存在或不可访问", code=404, status_code=404)
        if target.subsidiary_id and ctx.subsidiary_id and target.subsidiary_id != ctx.subsidiary_id:
            # 仅允许对本公司或集团级智能体反馈
            if target.status != "published":
                raise AppError("无权对该智能体提交反馈", code=403, status_code=403)

    req = AgentRequest(
        request_type=body.request_type,
        title=body.title.strip(),
        description=body.description or None,
        scope=body.scope if body.request_type == "new_agent" else "subsidiary",
        subsidiary_id=ctx.subsidiary_id,
        target_agent_id=target.id if target else None,
        submitter_id=ctx.id,
        assignee_id=(target.owner_id if target else None),
        status="claimed" if target else "open",  # 反馈直达作者，视为已认领待处理
        vote_count=1 if body.request_type == "new_agent" else 0,
    )
    db.add(req)
    await db.flush()  # 先刷新拿到 req.id，再写默认投票
    if body.request_type == "new_agent":
        db.add(AgentRequestVote(request_id=req.id, user_id=ctx.id))

    # 通知原则：新需求不群发；反馈仅直达作者
    if body.request_type == "agent_feedback" and target is not None:
        db.add(
            InAppNotification(
                recipient_id=target.owner_id,
                category="agent_feedback",
                ref_id=req.id,
                title=f"【智能体反馈】「{target.name}」收到新的使用建议",
                payload={
                    "link": "/studio/requests?tab=feedback",
                    "request_id": str(req.id),
                    "feedback_title": req.title,
                    "agent_name": target.name,
                },
            )
        )
    await write_audit(
        db,
        action_type="agent_request_create",
        user=ctx,
        target_id=str(req.id),
        request={"request_type": req.request_type, "title": req.title, "target_agent_id": str(req.target_agent_id) if req.target_agent_id else None},
        response={"status": req.status},
    )
    await db.commit()
    return ok(
        {"id": str(req.id), "status": req.status, "vote_count": req.vote_count},
        message="需求已提交进入心愿单，欢迎邀请同事 +1 附议" if req.request_type == "new_agent" else "反馈已送达智能体作者",
    )


@router.get("/api/v1/market/requests")
async def list_market_requests(
    sort: str = "hot",
    status: str = "",
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """需求心愿单：仅本子公司与集团级新需求，附当前用户投票态。"""
    q = select(AgentRequest).where(
        AgentRequest.request_type == "new_agent", _visible_filter(ctx)
    )
    if status:
        q = q.where(AgentRequest.status == status)
    order = AgentRequest.vote_count.desc() if sort == "hot" else AgentRequest.created_at.desc()
    rows = (await db.execute(q.order_by(order, AgentRequest.created_at.desc()).limit(200))).scalars().all()
    return ok(await _enrich(db, list(rows), ctx.id))


@router.post("/api/v1/market/requests/{request_id}/vote")
async def toggle_vote(
    request_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """切换 +1 附议：未投则加一，已投则取消。"""
    req = await db.get(AgentRequest, request_id)
    if not req or req.request_type != "new_agent":
        raise AppError("需求不存在", code=404, status_code=404)
    # 组织可见性校验，防跨子公司越权投票
    if req.scope != "group" and req.subsidiary_id and req.subsidiary_id != ctx.subsidiary_id:
        raise AppError("无权为其他子公司的需求附议", code=403, status_code=403)

    existing = (
        await db.execute(
            select(AgentRequestVote).where(
                AgentRequestVote.request_id == request_id, AgentRequestVote.user_id == ctx.id
            )
        )
    ).scalar_one_or_none()
    if existing:
        await db.delete(existing)
        req.vote_count = max(0, req.vote_count - 1)
        msg = "已取消附议"
    else:
        db.add(AgentRequestVote(request_id=request_id, user_id=ctx.id))
        req.vote_count += 1
        msg = "已 +1 附议"
    await db.commit()
    return ok({"vote_count": req.vote_count, "has_voted": existing is None}, message=msg)


# ==================== 开发工作室 ====================


@router.get("/api/v1/studio/requests")
async def list_studio_requests(
    tab: str = "pool",
    sort: str = "hot",
    status: str = "",
    ctx: UserContext = Depends(require_roles(*STUDIO_ROLES)),
    db: AsyncSession = Depends(get_db),
):
    """工作室三视图：pool 需求池 / feedback 收到的反馈 / mine 我负责的（auditor 只读）。"""
    if tab == "pool":
        q = select(AgentRequest).where(
            AgentRequest.request_type == "new_agent", _visible_filter(ctx)
        )
        if status:
            q = q.where(AgentRequest.status == status)
        order = AgentRequest.vote_count.desc() if sort == "hot" else AgentRequest.created_at.desc()
        rows = (await db.execute(q.order_by(order, AgentRequest.created_at.desc()).limit(200))).scalars().all()
    elif tab == "feedback":
        q = select(AgentRequest).where(AgentRequest.request_type == "agent_feedback")
        if ctx.role != "platform_admin":
            q = q.where(AgentRequest.assignee_id == ctx.id)
        rows = (await db.execute(q.order_by(AgentRequest.created_at.desc()).limit(200))).scalars().all()
    elif tab == "mine":
        rows = (
            await db.execute(
                select(AgentRequest)
                .where(AgentRequest.assignee_id == ctx.id)
                .order_by(AgentRequest.created_at.desc())
                .limit(200)
            )
        ).scalars().all()
    else:
        raise AppError("tab 仅支持 pool / feedback / mine", code=400, status_code=400)
    return ok(await _enrich(db, list(rows), ctx.id))


@router.post("/api/v1/studio/requests/{request_id}/claim")
async def claim_request(
    request_id: uuid.UUID,
    ctx: UserContext = Depends(require_roles("platform_admin", "developer")),
    db: AsyncSession = Depends(get_db),
):
    """认领新需求（原子更新防并发重复认领）。"""
    result = await db.execute(
        update(AgentRequest)
        .where(AgentRequest.id == request_id, AgentRequest.status == "open")
        .values(assignee_id=ctx.id, status="claimed")
    )
    if result.rowcount == 0:
        req = await db.get(AgentRequest, request_id)
        if not req:
            raise AppError("需求不存在", code=404, status_code=404)
        raise AppError("该需求已被认领或已结单", code="ALREADY_CLAIMED", status_code=409)
    await write_audit(
        db, action_type="agent_request_claim", user=ctx, target_id=str(request_id),
        request={"claim": True}, response={"status": "claimed"},
    )
    await db.commit()
    return ok({"id": str(request_id), "status": "claimed"}, message="认领成功，可开始创建智能体")


@router.patch("/api/v1/studio/requests/{request_id}/status")
async def close_request(
    request_id: uuid.UUID,
    body: StatusUpdate,
    ctx: UserContext = Depends(require_roles("platform_admin", "developer")),
    db: AsyncSession = Depends(get_db),
):
    """负责人或管理员结单（resolved / rejected），并通知原提交人。"""
    if body.status not in ("resolved", "rejected"):
        raise AppError("状态仅支持 resolved / rejected", code=400, status_code=400)
    req = await db.get(AgentRequest, request_id)
    if not req:
        raise AppError("需求不存在", code=404, status_code=404)
    if ctx.role != "platform_admin" and req.assignee_id != ctx.id:
        raise AppError("仅负责人或管理员可结单", code=403, status_code=403)
    req.status = body.status
    req.reply_note = body.reply_note or None
    await db.flush()
    outcome = "已解决" if body.status == "resolved" else "暂不处理"
    noun = "需求" if req.request_type == "new_agent" else "反馈"
    db.add(
        InAppNotification(
            recipient_id=req.submitter_id,
            category="agent_request_result",
            ref_id=req.id,
            title=f"【结果通知】你的{noun}「{req.title}」{outcome}",
            payload={
                "link": "/market?tab=wishes",
                "request_id": str(req.id),
                "status": req.status,
                "reply_note": req.reply_note,
            },
        )
    )
    await write_audit(
        db, action_type="agent_request_close", user=ctx, target_id=str(req.id),
        request={"status": body.status}, response={"reply_note": req.reply_note},
    )
    await db.commit()
    return ok({"id": str(req.id), "status": req.status}, message="已结单并通知提交人")


# ==================== 管理后台 ====================


@router.get("/api/v1/admin/requests")
async def admin_list_requests(
    subsidiary_id: str = "",
    request_type: str = "",
    status: str = "",
    ctx: UserContext = Depends(require_roles("platform_admin", "auditor")),
    db: AsyncSession = Depends(get_db),
):
    """全集团需求与反馈治理视图（auditor 只读）。"""
    q = select(AgentRequest)
    if subsidiary_id:
        q = q.where(AgentRequest.subsidiary_id == uuid.UUID(subsidiary_id))
    if request_type:
        q = q.where(AgentRequest.request_type == request_type)
    if status:
        q = q.where(AgentRequest.status == status)
    rows = (await db.execute(q.order_by(AgentRequest.created_at.desc()).limit(300))).scalars().all()
    return ok(await _enrich(db, list(rows), ctx.id))


@router.post("/api/v1/admin/requests/{request_id}/assign")
async def admin_assign_request(
    request_id: uuid.UUID,
    body: AssignBody,
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    """总管指派需求给开发者：此时才向被指派人推送「需求派单」待办。"""
    req = await db.get(AgentRequest, request_id)
    if not req:
        raise AppError("需求不存在", code=404, status_code=404)
    if req.status not in ("open", "claimed"):
        raise AppError("已结单的需求不可再指派", code=400, status_code=400)
    assignee = await db.get(User, body.assignee_id)
    if not assignee or not assignee.is_active or assignee.role not in WRITE_ROLES + ("dept_admin",):
        raise AppError("被指派人必须是启用状态的开发者或管理员", code=400, status_code=400)
    req.assignee_id = assignee.id
    req.status = "claimed"
    await db.flush()
    db.add(
        InAppNotification(
            recipient_id=assignee.id,
            category="agent_request_assign",
            ref_id=req.id,
            title=f"【需求派单】「{req.title}」已指派给你",
            payload={
                "link": "/studio/requests?tab=mine",
                "request_id": str(req.id),
                "title": req.title,
                "description": req.description,
            },
        )
    )
    await write_audit(
        db, action_type="agent_request_assign", user=ctx, target_id=str(req.id),
        request={"assignee_id": str(assignee.id)}, response={"status": "claimed"},
    )
    await db.commit()
    return ok({"id": str(req.id), "assignee_id": str(assignee.id), "status": "claimed"}, message=f"已指派给 {assignee.name}")
