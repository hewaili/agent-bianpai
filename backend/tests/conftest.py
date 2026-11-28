from __future__ import annotations

import asyncio
import json
import sys
from typing import AsyncIterator

import httpx
import pytest
import pytest_asyncio

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from app.bootstrap import DEPT_A_RD, SUB_A, bootstrap  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.db.models import User  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.digital_employee.service import init_checkpointer  # noqa: E402


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def client() -> AsyncIterator[httpx.AsyncClient]:
    await bootstrap()
    await init_checkpointer()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver", timeout=60) as c:
        yield c


async def login(client: httpx.AsyncClient, username: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["token"]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def parse_sse(text: str) -> list[dict]:
    events: list[dict] = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                raw = line[5:].strip()
                if raw:
                    try:
                        events.append(json.loads(raw))
                    except json.JSONDecodeError:
                        pass
    return events


@pytest_asyncio.fixture
async def temp_user() -> AsyncIterator[tuple[User, str]]:
    import uuid

    async with SessionLocal() as db:
        user = User(
            username=f"tmp_{uuid.uuid4().hex[:10]}",
            password_hash=hash_password("Pass@123"),
            employee_no=f"TMP-{uuid.uuid4().hex[:6].upper()}",
            name="临时测试员工",
            subsidiary_id=SUB_A,
            dept_id=DEPT_A_RD,
            role="user",
            clearance_level="internal",
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        token = create_access_token(user_id=str(user.id), token_version=user.token_version, role=user.role)
    yield user, token
    async with SessionLocal() as db:
        obj = await db.get(User, user.id)
        if obj:
            await db.delete(obj)
            await db.commit()


async def find_agent(client: httpx.AsyncClient, token: str, name_prefix: str) -> dict:
    # 工作室默认仅返回本人草稿；管理员用例尝试 scope=all 后再回退
    for scope in ("all", "mine"):
        resp = await client.get(f"/api/v1/agents?scope={scope}", headers=auth(token))
        if resp.status_code != 200:
            continue
        for a in resp.json()["data"]:
            if a["name"].startswith(name_prefix):
                return a
    raise AssertionError(f"未找到智能体：{name_prefix}")
