from __future__ import annotations

import hashlib
import json
import re

import httpx

from tests.conftest import auth, login


async def test_airgap_export_import_and_tamper_rejected(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    kbs = (await client.get("/api/v1/kb/knowledge-bases", headers=auth(admin))).json()["data"]
    kb = next(k for k in kbs if k["name"] == "集团制度库")

    export = (
        await client.post("/api/v1/airgap/export", headers=auth(admin), json={"kb_id": kb["id"]})
    ).json()["data"]
    assert export["documents"] >= 1
    checksum = export["sha256_checksum"]

    download = await client.get(f"/api/v1/airgap/packages/{export['id']}/download", headers=auth(admin))
    assert download.status_code == 200
    data = download.content
    assert hashlib.sha256(data).hexdigest() == checksum

    imported = await client.post(
        "/api/v1/airgap/import",
        headers=auth(admin),
        files={"file": ("policy.zls", data, "application/octet-stream")},
        data={"expected_sha256": checksum},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["data"]["documents"] >= 1

    tampered = bytearray(data)
    tampered[-1] ^= 0xFF
    rejected = await client.post(
        "/api/v1/airgap/import",
        headers=auth(admin),
        files={"file": ("tampered.zls", bytes(tampered), "application/octet-stream")},
        data={"expected_sha256": checksum},
    )
    assert rejected.status_code == 400
    assert "校验失败" in rejected.json()["message"]


async def test_audit_logs_are_masked_for_pii(client: httpx.AsyncClient):
    admin = await login(client, "admin_hq", "Admin@123")
    logs = (await client.get("/api/v1/audit/logs?limit=200", headers=auth(admin))).json()["data"]["items"]
    dump = json.dumps(logs, ensure_ascii=False)

    assert not re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", dump), "审计日志中不得出现明文手机号"
    assert not re.search(r"(?<!\d)\d{17}[\dXx](?!\d)", dump), "审计日志中不得出现明文身份证号"
    assert "finance@lingshu.com" not in dump

    auditor = await login(client, "auditor_hq", "Audit@123")
    write = await client.post("/api/v1/admin/users/20000000-0000-0000-0000-000000000002/disable", headers=auth(auditor))
    assert write.status_code == 403
