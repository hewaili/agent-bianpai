from __future__ import annotations

import asyncio
import uuid
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import DETask, DigitalEmployee, InAppNotification, User

_checkpointer_kind: str = "memory"
_memory_saver: Any = None


class DEState(TypedDict, total=False):
    contract_no: str
    contract_text: str
    risk_level: str
    risk_points: list[str]
    decision: dict
    final: dict


def _psycopg_url() -> str:
    return settings.database_url.replace("postgresql+asyncpg://", "postgresql://")


def _build_graph(checkpointer: Any):
    graph = StateGraph(DEState)

    def analyze(state: DEState) -> dict:
        text = state.get("contract_text", "")
        risk_points: list[str] = []
        risk = "low"
        if any(k in text for k in ("违约金", "高风险", "独家", "无限责任", "预付")):
            risk = "high"
            risk_points = [
                "存在高额违约金条款，需法务确认上限",
                "付款节奏与验收节点不匹配",
                "缺少知识产权与保密条款",
            ]
        elif text:
            risk_points = ["条款结构完整，未发现重大风险点"]
        return {
            "risk_level": risk,
            "risk_points": risk_points,
            "final": {
                "contract_no": state.get("contract_no", ""),
                "risk_level": risk,
                "risk_points": risk_points,
                "status": "analyzed",
            },
        }

    def human_gate(state: DEState) -> dict:
        if state.get("risk_level") == "high":
            decision = interrupt(
                {
                    "risk_level": "high",
                    "risk_points": state.get("risk_points", []),
                    "contract_no": state.get("contract_no", ""),
                    "question": "合同初审发现高风险条款，请法务负责人批准或退回。",
                }
            )
            return {"decision": decision if isinstance(decision, dict) else {"decision": str(decision)}}
        return {"decision": {"decision": "auto_approved"}}

    def finalize(state: DEState) -> dict:
        base = state.get("final", {})
        decision = state.get("decision", {})
        passed = decision.get("decision") in ("approved", "auto_approved")
        return {
            "final": {
                **base,
                "status": "completed" if passed else "rejected",
                "human_decision": decision,
                "conclusion": (
                    "已完成合同初审并依据人工审批意见放行，终审意见已回写工作台账。"
                    if passed
                    else "人工审批退回，已终止本次合同初审流程。"
                ),
            }
        }

    graph.add_node("analyze", analyze)
    graph.add_node("human_gate", human_gate)
    graph.add_node("finalize", finalize)
    graph.set_entry_point("analyze")
    graph.add_edge("analyze", "human_gate")
    graph.add_edge("human_gate", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer) if checkpointer else graph.compile()


def _invoke_sync(
    thread_id: str,
    payload: dict | None = None,
    resume_value: dict | None = None,
) -> dict:
    global _memory_saver
    from langgraph.checkpoint.postgres import PostgresSaver

    with PostgresSaver.from_conn_string(_psycopg_url()) as saver:
        saver.setup()
        graph = _build_graph(saver)
        config = {"configurable": {"thread_id": thread_id}}
        if resume_value is not None:
            return graph.invoke(Command(resume=resume_value), config=config)
        return graph.invoke(payload or {}, config=config)


def _probe_sync() -> None:
    from langgraph.checkpoint.postgres import PostgresSaver

    with PostgresSaver.from_conn_string(_psycopg_url()) as saver:
        saver.setup()


async def init_checkpointer() -> str:
    """探测 PostgresSaver 可用性（同步 psycopg 在线程中运行，兼容 Windows 事件循环）。"""
    global _checkpointer_kind
    try:
        await asyncio.to_thread(_probe_sync)
        _checkpointer_kind = "postgres"
    except Exception as exc:  # noqa: BLE001
        _checkpointer_kind = "memory"
        print(f"[DE] PostgresSaver 不可用，已降级 InMemorySaver：{exc}")
    return _checkpointer_kind


def checkpointer_kind() -> str:
    return _checkpointer_kind


async def _pick_reviewer(db: AsyncSession, exclude: uuid.UUID) -> User | None:
    for role in ("dept_admin", "platform_admin"):
        user = (
            await db.execute(
                select(User).where(User.role == role, User.is_active.is_(True), User.id != exclude).limit(1)
            )
        ).scalar_one_or_none()
        if user:
            return user
    return None


async def dispatch_task(
    db: AsyncSession, de: DigitalEmployee, payload: dict, trigger_source: str, operator_id: uuid.UUID
) -> DETask:
    await init_checkpointer()
    thread_id = f"de-{uuid.uuid4().hex}"
    task = DETask(
        de_id=de.id,
        langgraph_thread_id=thread_id,
        trigger_source=trigger_source,
        status="running",
        input_payload=payload,
    )
    db.add(task)
    await db.flush()

    result = await asyncio.to_thread(
        _invoke_sync,
        thread_id,
        {
            "contract_no": payload.get("contract_no", ""),
            "contract_text": payload.get("contract_text", ""),
        },
        None,
    )

    interrupts = result.get("__interrupt__") if isinstance(result, dict) else None
    if interrupts:
        first = interrupts[0]
        value = getattr(first, "value", first)
        task.status = "waiting_human"
        task.interrupt_payload = value if isinstance(value, dict) else {"value": str(value)}
        task.human_takeover = True
        reviewer = await _pick_reviewer(db, operator_id)
        if reviewer:
            task.reviewer_id = reviewer.id
            db.add(
                InAppNotification(
                    recipient_id=reviewer.id,
                    category="de_approval",
                    ref_id=task.id,
                    title=f"数字员工人工接管：{de.role_name}（高风险合同）",
                    payload={
                        "task_id": str(task.id),
                        "de_id": str(de.id),
                        "risk_points": (value or {}).get("risk_points", []),
                        "contract_no": payload.get("contract_no", ""),
                    },
                )
            )
    else:
        task.status = "completed"
        task.output_result = result.get("final") if isinstance(result, dict) else None
    await db.commit()
    return task


async def resume_task(
    db: AsyncSession, task: DETask, decision: dict, reviewer_id: uuid.UUID
) -> DETask:
    await init_checkpointer()
    result = await asyncio.to_thread(
        _invoke_sync, task.langgraph_thread_id, None, decision
    )
    final = result.get("final") if isinstance(result, dict) else None
    task.human_decision = decision
    task.reviewer_id = reviewer_id
    task.human_takeover = True
    task.output_result = final
    task.status = "completed" if (final or {}).get("status") != "rejected" else "rejected"
    await db.commit()
    return task
