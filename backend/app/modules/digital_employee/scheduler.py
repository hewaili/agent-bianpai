"""数字员工定时触发调度器：APScheduler + Cron 表达式。

设计要点：
- AsyncIOScheduler 单例，随 FastAPI lifespan 启停；
- sync_scheduled_jobs() 以数据库为权威配置源，全量对账式注册（replace_existing）；
- 定时回调 _run_scheduled 无登录用户：operator 取 de.owner_id，审计写 user=None。
"""

from __future__ import annotations

import uuid
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.database import SessionLocal
from app.core.response import AppError
from app.db.models import DigitalEmployee
from app.modules.digital_employee.service import dispatch_task

scheduler = AsyncIOScheduler(
    job_defaults={"misfire_grace_time": 60, "coalesce": True, "max_instances": 1}
)


def validate_cron(expr: str) -> str:
    """校验标准 5 段 Cron 表达式，非法抛 AppError。"""
    expr = (expr or "").strip()
    try:
        CronTrigger.from_crontab(expr)
    except ValueError as exc:
        raise AppError(
            f"Cron 表达式非法：{exc}", code="INVALID_CRON", status_code=400
        ) from exc
    return expr


def _job_id(de_id: uuid.UUID | str) -> str:
    return f"de-cron-{de_id}"


async def _run_scheduled(de_id: str) -> None:
    """定时回调：新开会话派发任务，任何异常只记录不抛（调度器内不能炸）。"""
    try:
        async with SessionLocal() as db:
            de = await db.get(DigitalEmployee, uuid.UUID(de_id))
            if de is None or (de.trigger_config or {}).get("enabled") is False:
                return
            payload = (de.trigger_config or {}).get("input_payload") or {}
            task = await dispatch_task(
                db, de, dict(payload), "schedule", de.owner_id
            )
            await write_audit(
                db,
                action_type="de_task_dispatch",
                user=None,
                target_id=str(task.id),
                request={"trigger": "schedule", "cron": (de.trigger_config or {}).get("cron"), "payload": payload},
                response={"status": task.status},
            )
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        print(f"[DE-Scheduler] 定时任务执行失败 de={de_id}: {exc}")


async def sync_scheduled_jobs(db: AsyncSession | None = None) -> int:
    """以数据库为准全量对账 cron 任务；返回已注册数量。"""
    if db is None:
        async with SessionLocal() as session:
            return await sync_scheduled_jobs(session)
    rows = (
        await db.execute(select(DigitalEmployee))
    ).scalars().all()
    expected: dict[str, Any] = {}
    for de in rows:
        cfg = de.trigger_config or {}
        if cfg.get("type") == "cron" and cfg.get("enabled") is not False and cfg.get("cron"):
            expected[_job_id(de.id)] = de
    for job in list(scheduler.get_jobs()):
        if job.id.startswith("de-cron-") and job.id not in expected:
            scheduler.remove_job(job.id)
    for job_id, de in expected.items():
        trigger = CronTrigger.from_crontab(de.trigger_config["cron"])
        scheduler.add_job(
            _run_scheduled,
            trigger=trigger,
            id=job_id,
            args=[str(de.id)],
            replace_existing=True,
        )
    return len(expected)


async def _escalate_stale_tasks() -> None:
    """L-07 超时升级：扫描 waiting_human 超过阈值（默认 30 分钟）的任务，向审批人发升级通知。

    - 阈值可按岗位 escalation_rules.timeout_minutes 覆盖；
    - 以既有 de_escalation 通知去重，保证每任务只升级一次。
    """
    from datetime import datetime, timedelta, timezone

    from app.db.models import DETask, InAppNotification

    try:
        async with SessionLocal() as db:
            stale = (
                await db.execute(
                    select(DETask).where(DETask.status == "waiting_human")
                )
            ).scalars().all()
            now = datetime.now(timezone.utc)
            for task in stale:
                de = await db.get(DigitalEmployee, task.de_id)
                if not de:
                    continue
                timeout_min = (de.escalation_rules or {}).get("timeout_minutes", 30)
                baseline = task.updated_at or task.created_at
                if baseline is None or now - baseline.replace(tzinfo=timezone.utc) < timedelta(minutes=timeout_min):
                    continue
                # 去重：已升级过的任务不再重复通知
                existing = (
                    await db.execute(
                        select(InAppNotification).where(
                            InAppNotification.category == "de_escalation",
                            InAppNotification.ref_id == task.id,
                        )
                    )
                ).scalar_one_or_none()
                if existing:
                    continue
                approver_id = task.reviewer_id or (await _pick_fallback_admin(db))
                if approver_id is None:
                    continue
                db.add(
                    InAppNotification(
                        recipient_id=approver_id,
                        category="de_escalation",
                        ref_id=task.id,
                        title=f"【超时升级】数字员工任务待审批已超 {timeout_min} 分钟",
                        payload={
                            "content": (
                                f"岗位「{de.role_name}」的任务 {str(task.id)[:8]}（"
                                f"{(task.input_payload or {}).get('contract_no', '')}）"
                                f"处于待人工接管状态已超过 {timeout_min} 分钟，请尽快处理或转交。"
                            )
                        },
                    )
                )
                await write_audit(
                    db,
                    action_type="de_task_escalated",
                    user=None,
                    target_id=str(task.id),
                    request={"timeout_minutes": timeout_min},
                    response={"escalated_to": str(approver_id)},
                )
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        print(f"[DE-Scheduler] 超时升级扫描失败：{exc}")


async def _pick_fallback_admin(db: AsyncSession) -> uuid.UUID | None:
    from app.db.models import User

    admin = (
        await db.execute(select(User).where(User.role == "platform_admin", User.is_active.is_(True)))
    ).scalars().first()
    return admin.id if admin else None


async def start_scheduler() -> int:
    count = await sync_scheduled_jobs()
    if not scheduler.running:
        scheduler.start()
        # L-07：每 5 分钟扫描一次超时待审批任务
        from apscheduler.triggers.interval import IntervalTrigger

        scheduler.add_job(
            _escalate_stale_tasks,
            trigger=IntervalTrigger(minutes=5),
            id="de-escalation-scan",
            replace_existing=True,
        )
    print(f"[DE-Scheduler] 已启动 · 注册定时数字员工 {count} 个 · 超时升级巡检每 5 分钟")
    return count


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
        print("[DE-Scheduler] 已停止")
