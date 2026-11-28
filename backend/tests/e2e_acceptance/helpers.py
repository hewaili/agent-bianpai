from __future__ import annotations

import uuid

import httpx
from sqlalchemy import text

from app.core.database import SessionLocal
from tests.conftest import auth


def e2e_name(tag: str) -> str:
    return f"E2E-{tag}-{uuid.uuid4().hex[:6]}"


async def policy_kb_id(client: httpx.AsyncClient, token: str) -> str:
    kbs = (await client.get("/api/v1/kb/knowledge-bases", headers=auth(token))).json()["data"]
    return next(k["id"] for k in kbs if k["name"] == "集团制度库")


async def upload_markdown(
    client: httpx.AsyncClient,
    token: str,
    kb_id: str,
    title: str,
    content: str,
    classification: str = "public",
) -> dict:
    resp = await client.post(
        "/api/v1/kb/documents",
        headers=auth(token),
        files={"file": (f"{title}.md", content.encode("utf-8"), "text/markdown")},
        data={
            "kb_id": kb_id,
            "title": title,
            "classification": classification,
            "folder_path": "/E2E",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


async def create_agent(
    client: httpx.AsyncClient,
    token: str,
    name: str,
    dsl: dict,
    *,
    mode: str = "workflow",
    publish: bool = True,
) -> dict:
    resp = await client.post(
        "/api/v1/agents",
        headers=auth(token),
        json={"name": name, "description": "E2E 自动化验收", "mode": mode, "dsl": dsl},
    )
    assert resp.status_code == 200, resp.text
    agent = resp.json()["data"]
    if publish:
        pub = await client.post(f"/api/v1/agents/{agent['id']}/publish", headers=auth(token))
        assert pub.status_code == 200, pub.text
        agent = pub.json()["data"]
    return agent


async def delete_document(doc_id: str) -> None:
    async with SessionLocal() as db:
        await db.execute(text("DELETE FROM documents WHERE id = :id"), {"id": uuid.UUID(doc_id)})
        await db.commit()


async def delete_gap(gap_id: str) -> None:
    async with SessionLocal() as db:
        await db.execute(
            text("DELETE FROM knowledge_gaps WHERE id = :id"), {"id": uuid.UUID(gap_id)}
        )
        await db.commit()


async def delete_task(task_id: str) -> None:
    async with SessionLocal() as db:
        await db.execute(
            text("DELETE FROM in_app_notifications WHERE ref_id = :id"), {"id": uuid.UUID(task_id)}
        )
        await db.execute(
            text("DELETE FROM de_tasks WHERE id = :id"), {"id": uuid.UUID(task_id)}
        )
        await db.commit()


async def cleanup_e2e_artifacts() -> None:
    """只清理带 E2E- 标记的测试产物，不触碰演示种子数据。"""
    async with SessionLocal() as db:
        agent_ids = [
            r[0]
            for r in (
                await db.execute(text("SELECT id FROM agents WHERE name LIKE 'E2E-%'"))
            ).all()
        ]
        item_ids = [
            r[0]
            for r in (
                await db.execute(text("SELECT id FROM marketplace_items WHERE title LIKE 'E2E-%'"))
            ).all()
        ]
        task_ids = [
            r[0]
            for r in (
                await db.execute(
                    text("SELECT id FROM de_tasks WHERE input_payload->>'contract_no' LIKE 'E2E-%'")
                )
            ).all()
        ]
        doc_ids = [
            r[0]
            for r in (
                await db.execute(text("SELECT id FROM documents WHERE title LIKE 'E2E-%'"))
            ).all()
        ]

        for item_id in item_ids:
            await db.execute(
                text("DELETE FROM in_app_notifications WHERE ref_id = :id"), {"id": item_id}
            )
            await db.execute(
                text("DELETE FROM marketplace_reviews WHERE item_id = :id"), {"id": item_id}
            )
            await db.execute(
                text("DELETE FROM subscriptions WHERE item_id = :id"), {"id": item_id}
            )
            await db.execute(
                text("DELETE FROM marketplace_items WHERE id = :id"), {"id": item_id}
            )

        for agent_id in agent_ids:
            await db.execute(
                text("DELETE FROM agent_versions WHERE agent_id = :id"), {"id": agent_id}
            )
            await db.execute(text("DELETE FROM agents WHERE id = :id"), {"id": agent_id})

        for task_id in task_ids:
            await db.execute(
                text("DELETE FROM in_app_notifications WHERE ref_id = :id"), {"id": task_id}
            )
            await db.execute(text("DELETE FROM de_tasks WHERE id = :id"), {"id": task_id})

        for doc_id in doc_ids:
            await db.execute(
                text("DELETE FROM document_chunks WHERE doc_id = :id"), {"id": doc_id}
            )
            await db.execute(text("DELETE FROM documents WHERE id = :id"), {"id": doc_id})

        await db.execute(
            text("DELETE FROM knowledge_gaps WHERE query_text LIKE '%E2E-%'")
        )
        await db.commit()
