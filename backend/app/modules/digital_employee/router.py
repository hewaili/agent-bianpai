from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.database import get_db
from app.core.deps import UserContext, get_current_user, require_roles
from app.core.response import AppError, ok
from app.db.models import Agent, DETask, DigitalEmployee
from app.modules.digital_employee.scheduler import (
    sync_scheduled_jobs,
    validate_cron,
)
from app.modules.digital_employee.service import checkpointer_kind, dispatch_task, resume_task

router = APIRouter(prefix="/api/v1/de", tags=["M6 数字员工"])

TRIGGER_TYPES = {"manual", "cron", "webhook"}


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


def _validate_trigger_config(cfg: dict) -> dict:
    """校验并规范化触发配置；cron 需合法表达式，webhook 自动生成密钥。"""
    cfg = dict(cfg or {})
    t = cfg.get("type", "manual")
    if t not in TRIGGER_TYPES:
        raise AppError(
            f"触发方式仅支持 {sorted(TRIGGER_TYPES)}", code="INVALID_TRIGGER_TYPE", status_code=400
        )
    if t == "cron":
        cfg["cron"] = validate_cron(cfg.get("cron", ""))
    if t == "webhook" and not cfg.get("webhook_secret"):
        cfg["webhook_secret"] = secrets.token_hex(32)
    cfg.setdefault("enabled", True)
    return cfg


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
    trigger_config = _validate_trigger_config(body.trigger_config)
    de = DigitalEmployee(
        role_name=body.role_name,
        agent_id=body.agent_id,
        trigger_config=trigger_config,
        escalation_rules=body.escalation_rules,
        owner_id=ctx.id,
    )
    db.add(de)
    await db.commit()
    await sync_scheduled_jobs(db)
    return ok({
        "id": str(de.id),
        "role_name": de.role_name,
        "trigger_config": {k: v for k, v in trigger_config.items() if k != "webhook_secret"},
    })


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


@router.post("/webhook/{de_id}")
async def webhook_dispatch(
    de_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """外部系统事件触发（免 JWT，HMAC-SHA256 签名校验）。

    签名规则：Header `X-Signature: sha256=<hex>`，
    其中 hex = HMAC_SHA256(webhook_secret, 原始请求 body).hexdigest()。
    """
    de = await db.get(DigitalEmployee, de_id)
    if not de or (de.trigger_config or {}).get("type") != "webhook":
        raise AppError("Webhook 端点不存在", code=404, status_code=404)
    if (de.trigger_config or {}).get("enabled") is False:
        raise AppError("该数字员工已停用", code=403, status_code=403)

    secret = (de.trigger_config or {}).get("webhook_secret", "")
    raw_body = await request.body()
    provided = (request.headers.get("X-Signature") or "").strip()
    expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()

    if not provided or not hmac.compare_digest(provided, expected):
        client_ip = request.headers.get("X-Forwarded-For", request.client.host if request.client else "unknown")
        await write_audit(
            db,
            action_type="de_webhook_rejected",
            status="blocked_bad_signature",
            user=None,
            target_id=str(de.id),
            request={"client_ip": client_ip, "signature": provided[:24] + "..." if provided else ""},
            response={"reason": "invalid signature"},
        )
        await db.commit()
        raise AppError("Webhook 签名校验失败", code="BAD_SIGNATURE", status_code=401)

    try:
        payload = json.loads(raw_body or b"{}")
        if not isinstance(payload, dict):
            raise ValueError("body 必须是 JSON 对象")
    except ValueError as exc:
        raise AppError(f"请求体必须是 JSON 对象：{exc}", code=400, status_code=400) from exc

    task = await dispatch_task(db, de, payload, "webhook", de.owner_id)
    await write_audit(
        db,
        action_type="de_task_dispatch",
        user=None,
        target_id=str(task.id),
        request={"trigger": "webhook", "payload": payload},
        response={"status": task.status},
    )
    await db.commit()
    return ok(
        {
            "id": str(task.id),
            "status": task.status,
            "interrupt_payload": task.interrupt_payload,
            "output_result": task.output_result,
        },
        message="Webhook 事件已受理并派发任务",
    )


@router.get("/{de_id}/webhook-info")
async def webhook_info(
    de_id: uuid.UUID,
    request: Request,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """查看 Webhook 调用地址与密钥（owner 或管理员）。"""
    de = await db.get(DigitalEmployee, de_id)
    if not de:
        raise AppError("数字员工不存在", code=404, status_code=404)
    if ctx.id != de.owner_id and ctx.role not in ("platform_admin", "dept_admin"):
        raise AppError("无权查看该数字员工的 Webhook 配置", code=403, status_code=403)
    if (de.trigger_config or {}).get("type") != "webhook":
        raise AppError("该数字员工未启用 Webhook 触发", code=400, status_code=400)
    base = str(request.base_url).rstrip("/")
    return ok(
        {
            "de_id": str(de.id),
            "url": f"{base}/api/v1/de/webhook/{de.id}",
            "secret": de.trigger_config.get("webhook_secret", ""),
            "signature_hint": 'Header "X-Signature: sha256=<HMAC_SHA256(secret, raw_body)>"',
        }
    )
