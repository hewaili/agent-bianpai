from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.database import get_db
from app.core.deps import UserContext, get_current_user, require_roles
from app.core.response import AppError, ok
from app.db.models import Agent, DETask, DigitalEmployee
from app.modules.digital_employee.service import checkpointer_kind, dispatch_task, resume_task

router = APIRouter(prefix="/api/v1/de", tags=["M6 数字员工"])


class DECreate(BaseModel):
    role_name: str
    agent_id: uuid.UUID
    trigger_config: dict = {"type": "manual"}
    escalation_rules: dict = {"high_risk": "human_approval"}


class TaskCreate(BaseModel):
    de_id: uuid.UUID
    input_payload: dict = {}
    trigger_source: str = "manual"


class ResumeBody(BaseModel):
    decision: str = "approved"
    comment: str = ""


@router.get("")
async def list_de(
    ctx: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    rows = (await db.execute(select(DigitalEmployee).order_by(DigitalEmployee.created_at.desc()))).scalars().all()
    agents = {str(a.id): a.name for a in (await db.execute(select(Agent))).scalars().all()}
    return ok(
        [
            {
                "id": str(d.id),
                "role_name": d.role_name,
                "agent_id": str(d.agent_id),
                "agent_name": agents.get(str(d.agent_id), "—"),
                "trigger_config": d.trigger_config,
                "escalation_rules": d.escalation_rules,
            }
            for d in rows
        ]
    )


@router.post("")
async def create_de(
    body: DECreate,
    ctx: UserContext = Depends(require_roles("platform_admin", "developer", "dept_admin")),
    db: AsyncSession = Depends(get_db),
):
    agent = await db.get(Agent, body.agent_id)
    if not agent:
        raise AppError("智能体不存在", code=404, status_code=404)
    de = DigitalEmployee(
        role_name=body.role_name,
        agent_id=body.agent_id,
        trigger_config=body.trigger_config,
        escalation_rules=body.escalation_rules,
        owner_id=ctx.id,
    )
    db.add(de)
    await db.commit()
    return ok({"id": str(de.id), "role_name": de.role_name})


@router.get("/tasks")
async def list_tasks(
    ctx: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    rows = (await db.execute(select(DETask).order_by(DETask.created_at.desc()).limit(100))).scalars().all()
    return ok(
        [
            {
                "id": str(t.id),
                "de_id": str(t.de_id),
                "status": t.status,
                "trigger_source": t.trigger_source,
                "langgraph_thread_id": t.langgraph_thread_id,
                "input_payload": t.input_payload,
                "interrupt_payload": t.interrupt_payload,
                "human_decision": t.human_decision,
                "output_result": t.output_result,
                "reviewer_id": str(t.reviewer_id) if t.reviewer_id else None,
                "created_at": t.created_at.isoformat(),
            }
            for t in rows
        ]
    )


@router.post("/tasks")
async def create_task(
    body: TaskCreate,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    de = await db.get(DigitalEmployee, body.de_id)
    if not de:
        raise AppError("数字员工不存在", code=404, status_code=404)
    task = await dispatch_task(db, de, body.input_payload, body.trigger_source, ctx.id)
    await write_audit(
        db,
        action_type="de_task_dispatch",
        user=ctx,
        target_id=str(task.id),
        request=body.input_payload,
        response={"status": task.status, "checkpointer": checkpointer_kind()},
    )
    await db.commit()
    return ok(
        {
            "id": str(task.id),
            "status": task.status,
            "interrupt_payload": task.interrupt_payload,
            "output_result": task.output_result,
            "checkpointer": checkpointer_kind(),
        }
    )


@router.post("/tasks/{task_id}/resume")
async def resume(
    task_id: uuid.UUID,
    body: ResumeBody,
    ctx: UserContext = Depends(require_roles("platform_admin", "dept_admin", "developer")),
    db: AsyncSession = Depends(get_db),
):
    task = await db.get(DETask, task_id)
    if not task:
        raise AppError("任务不存在", code=404, status_code=404)
    if task.status != "waiting_human":
        raise AppError("该任务当前不处于待人工审批状态", code=400, status_code=400)
    task = await resume_task(
        db, task, {"decision": body.decision, "comment": body.comment}, ctx.id
    )
    await write_audit(
        db,
        action_type="de_task_resume",
        user=ctx,
        target_id=str(task.id),
        request={"decision": body.decision, "comment": body.comment},
        response={"status": task.status},
    )
    await db.commit()
    return ok(
        {
            "id": str(task.id),
            "status": task.status,
            "output_result": task.output_result,
        },
        message="已从断点唤醒并完成续跑",
    )
