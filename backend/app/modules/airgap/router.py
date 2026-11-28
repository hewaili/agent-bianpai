from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from datetime import datetime

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.embeddings import embed_texts
from app.adapters.storage.extract import extract_text
from app.adapters.storage import sha256_bytes, storage
from app.core.audit import write_audit
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import UserContext, get_current_user, require_roles
from app.core.response import AppError, ok
from app.db.models import AirgapPackage, Document, DocumentChunk, KnowledgeBase
from app.modules.dms_kb.chunking import split_document
from app.modules.dms_kb.text_index import segment_for_index

router = APIRouter(prefix="/api/v1/airgap", tags=["M8 涉密离线摆渡"])


class ExportBody(BaseModel):
    kb_id: uuid.UUID
    package_name: str | None = None


def _key() -> bytes:
    return hashlib.sha256(settings.credential_aes_key.encode("utf-8")).digest()


def _encrypt(data: bytes) -> bytes:
    nonce = uuid.uuid4().bytes[:12]
    return nonce + AESGCM(_key()).encrypt(nonce, data, None)


def _decrypt(data: bytes) -> bytes:
    return AESGCM(_key()).decrypt(data[:12], data[12:], None)


@router.get("/packages")
async def list_packages(
    ctx: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    rows = (await db.execute(select(AirgapPackage).order_by(AirgapPackage.created_at.desc()))).scalars().all()
    return ok(
        [
            {
                "id": str(p.id),
                "direction": p.direction,
                "package_name": p.package_name,
                "sha256_checksum": p.sha256_checksum,
                "manifest": p.manifest,
                "status": p.status,
                "created_at": p.created_at.isoformat(),
            }
            for p in rows
        ]
    )


@router.post("/export")
async def export_package(
    body: ExportBody,
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    kb = await db.get(KnowledgeBase, body.kb_id)
    if not kb:
        raise AppError("知识库不存在", code=404, status_code=404)
    docs = (
        await db.execute(select(Document).where(Document.kb_id == kb.id))
    ).scalars().all()

    manifest = {
        "format": "zls-3.1",
        "exported_at": datetime.now().isoformat(),
        "kb": {"id": str(kb.id), "name": kb.name, "classification": kb.classification},
        "documents": [],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for doc in docs:
            try:
                raw = storage.read(doc.object_key)
            except FileNotFoundError:
                continue
            zf.writestr(f"files/{doc.id}.{doc.file_ext}", raw)
            manifest["documents"].append(
                {
                    "id": str(doc.id),
                    "title": doc.title,
                    "file_ext": doc.file_ext,
                    "classification": doc.classification,
                    "file_hash": doc.file_hash,
                    "drawing_metadata": doc.drawing_metadata,
                }
            )
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    encrypted = _encrypt(buf.getvalue())
    name = body.package_name or f"{kb.name}-{datetime.now().strftime('%Y%m%d%H%M')}"
    object_key = f"airgap/{uuid.uuid4().hex}.zls"
    storage.save(object_key, encrypted)
    checksum = sha256_bytes(encrypted)
    record = AirgapPackage(
        direction="export",
        package_name=f"{name}.zls",
        sha256_checksum=checksum,
        manifest={**manifest, "object_key": object_key},
        operator_id=ctx.id,
        status="exported",
    )
    db.add(record)
    await write_audit(
        db,
        action_type="airgap_export",
        user=ctx,
        target_id=str(record.id),
        request={"kb_id": str(kb.id)},
        response={"sha256": checksum, "documents": len(manifest["documents"])},
    )
    await db.commit()
    return ok(
        {
            "id": str(record.id),
            "package_name": record.package_name,
            "sha256_checksum": checksum,
            "documents": len(manifest["documents"]),
        },
        message="已导出 AES-256 加密摆渡包",
    )


@router.get("/packages/{package_id}/download")
async def download_package(
    package_id: uuid.UUID,
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    record = await db.get(AirgapPackage, package_id)
    if not record or not record.manifest.get("object_key"):
        raise AppError("摆渡包不存在", code=404, status_code=404)
    try:
        data = storage.read(record.manifest["object_key"])
    except Exception as exc:  # noqa: BLE001
        raise AppError("摆渡包文件不存在", code=404, status_code=404) from exc
    from urllib.parse import quote

    filename = quote(record.package_name)
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.post("/import")
async def import_package(
    file: UploadFile = File(...),
    expected_sha256: str = Form(...),
    ctx: UserContext = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
):
    data = await file.read()
    actual = sha256_bytes(data)
    if actual != expected_sha256:
        await write_audit(
            db,
            action_type="airgap_import",
            status="rejected",
            user=ctx,
            request={"filename": file.filename, "expected": expected_sha256},
            response={"actual": actual, "reason": "sha256_mismatch"},
        )
        await db.commit()
        raise AppError("SHA-256 校验失败，摆渡包可能被篡改，已拒绝导入", code=400, status_code=400)

    try:
        raw = _decrypt(data)
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            kb = KnowledgeBase(
                name=f"涉密导入-{manifest.get('kb', {}).get('name', '知识包')}",
                description=f"由摆渡包导入（{manifest.get('exported_at')}）",
                subsidiary_id=ctx.subsidiary_id,
                dept_id=ctx.dept_id,
                classification=manifest.get("kb", {}).get("classification", "confidential"),
                owner_id=ctx.id,
            )
            db.add(kb)
            await db.flush()
            count = 0
            for meta in manifest.get("documents", []):
                ext = meta.get("file_ext", "txt")
                try:
                    content_bytes = zf.read(f"files/{meta['id']}.{ext}")
                except KeyError:
                    continue
                object_key = f"kb/{kb.id}/{uuid.uuid4().hex}.{ext}"
                storage.save(object_key, content_bytes)
                doc = Document(
                    kb_id=kb.id,
                    title=meta.get("title", "导入文档"),
                    file_ext=ext,
                    object_key=object_key,
                    file_hash=meta.get("file_hash", sha256_bytes(content_bytes)),
                    status="active",
                    classification=meta.get("classification", kb.classification),
                    subsidiary_id=ctx.subsidiary_id,
                    dept_id=ctx.dept_id,
                    is_drawing=ext in ("dwg", "step", "stp", "dxf"),
                    drawing_metadata=meta.get("drawing_metadata") or {},
                    allow_download=False,
                    uploaded_by=ctx.id,
                )
                db.add(doc)
                await db.flush()
                doc_is_drawing = ext in ("dwg", "step", "stp", "dxf")
                doc_chunks = split_document(
                    extract_text(ext, content_bytes),
                    is_drawing=doc_is_drawing,
                    drawing_metadata=meta.get("drawing_metadata") or {},
                )
                doc_vectors = (
                    await embed_texts([c["content"] for c in doc_chunks]) if doc_chunks else []
                )
                for i, ch in enumerate(doc_chunks):
                    db.add(
                        DocumentChunk(
                            doc_id=doc.id,
                            kb_id=kb.id,
                            chunk_index=i,
                            content=ch["content"],
                            content_tsv=func.to_tsvector(
                                "simple", segment_for_index(ch["content"])
                            ),
                            location_meta=ch["location_meta"],
                            embedding=doc_vectors[i],
                            subsidiary_id=ctx.subsidiary_id,
                            dept_id=ctx.dept_id,
                            classification=doc.classification,
                            doc_status="active",
                        )
                    )
                count += 1
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise AppError(f"摆渡包解析失败：{exc}", code=400, status_code=400) from exc

    record = AirgapPackage(
        direction="import",
        package_name=file.filename or "import.zls",
        sha256_checksum=actual,
        manifest={"kb_id": str(kb.id), "documents": count},
        operator_id=ctx.id,
        status="imported",
    )
    db.add(record)
    await write_audit(
        db,
        action_type="airgap_import",
        user=ctx,
        target_id=str(record.id),
        request={"filename": file.filename},
        response={"kb_id": str(kb.id), "documents": count, "sha256": actual},
    )
    await db.commit()
    return ok(
        {"kb_id": str(kb.id), "documents": count, "sha256": actual},
        message="验签通过，已解密导入并重建本地索引",
    )
