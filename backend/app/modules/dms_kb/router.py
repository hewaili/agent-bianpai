from __future__ import annotations

import json
import re
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.llm.embeddings import embed_texts
from app.adapters.storage.extract import extract_text
from app.adapters.storage import sha256_bytes, storage
from app.core.audit import write_audit
from app.core.database import get_db
from app.core.deps import UserContext, get_current_user, require_roles
from app.core.response import AppError, ok
from app.db.models import (
    Document,
    DocumentChunk,
    InAppNotification,
    KnowledgeBase,
    KnowledgeGap,
    Organization,
    User,
)
from app.modules.dms_kb.chunking import split_document
from app.modules.dms_kb.retrieval import (
    can_access_document,
    list_visible_documents,
    retrieve_chunks,
)
from app.modules.dms_kb.text_index import segment_for_index

router = APIRouter(prefix="/api/v1/kb", tags=["M2 轻量 DMS 与知识库"])

DRAWING_EXTS = {"dwg", "step", "stp", "igs", "iges", "sldprt", "dxf"}


class KBCreate(BaseModel):
    name: str
    description: str = ""
    classification: str = "internal"


class StatusBody(BaseModel):
    status: str


class GapUpdate(BaseModel):
    status: str


class SearchBody(BaseModel):
    query: str = Field(min_length=1)
    kb_ids: list[uuid.UUID] = Field(default_factory=list)
    top_k: int | None = None
    threshold: float | None = None


def _doc_dict(doc: Document, kb_name: str | None = None) -> dict:
    return {
        "id": str(doc.id),
        "kb_id": str(doc.kb_id),
        "kb_name": kb_name,
        "title": doc.title,
        "folder_path": doc.folder_path,
        "file_ext": doc.file_ext,
        "version": doc.version,
        "status": doc.status,
        "classification": doc.classification,
        "subsidiary_id": str(doc.subsidiary_id) if doc.subsidiary_id else None,
        "dept_id": str(doc.dept_id) if doc.dept_id else None,
        "is_drawing": doc.is_drawing,
        "drawing_metadata": doc.drawing_metadata or {},
        "allow_download": doc.allow_download,
        "created_at": doc.created_at.isoformat(),
    }


async def _visible_kbs(db: AsyncSession, ctx: UserContext) -> list[KnowledgeBase]:
    stmt = select(KnowledgeBase)
    if not ctx.is_hq_global_admin:
        sub = str(ctx.subsidiary_id) if ctx.subsidiary_id else str(uuid.uuid4())
        dept = str(ctx.dept_id) if ctx.dept_id else str(uuid.uuid4())
        from sqlalchemy import text as sqltext

        stmt = stmt.where(
            sqltext(
                "(knowledge_bases.classification = 'public' OR ("
                "knowledge_bases.subsidiary_id = :s "
                "AND knowledge_bases.classification <= CAST(:c AS classification_level) "
                "AND (knowledge_bases.dept_id IS NULL OR knowledge_bases.dept_id = :d)))"
            )
        ).params(s=sub, c=ctx.clearance_level, d=dept)
    return list((await db.execute(stmt)).scalars().all())


@router.get("/knowledge-bases")
async def list_kbs(
    ctx: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    kbs = await _visible_kbs(db, ctx)
    return ok(
        [
            {
                "id": str(k.id),
                "name": k.name,
                "description": k.description,
                "classification": k.classification,
                "subsidiary_id": str(k.subsidiary_id) if k.subsidiary_id else None,
                "dept_id": str(k.dept_id) if k.dept_id else None,
                "embedding_model": k.embedding_model,
            }
            for k in kbs
        ]
    )


@router.post("/knowledge-bases")
async def create_kb(
    body: KBCreate,
    ctx: UserContext = Depends(require_roles("platform_admin", "developer", "dept_admin")),
    db: AsyncSession = Depends(get_db),
):
    kb = KnowledgeBase(
        name=body.name,
        description=body.description,
        subsidiary_id=ctx.subsidiary_id,
        dept_id=ctx.dept_id,
        classification=body.classification,
        owner_id=ctx.id,
    )
    db.add(kb)
    await db.commit()
    return ok({"id": str(kb.id), "name": kb.name})


@router.post("/search")
async def hybrid_search(
    body: SearchBody,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """离线混合检索：权限前置 + 向量/全文双路 + RRF + 本地精排 + 严格门控。"""
    result = await retrieve_chunks(
        db,
        ctx,
        query=body.query,
        kb_ids=body.kb_ids or None,
        top_k=body.top_k,
        threshold=body.threshold,
        record_gap=True,
    )
    await write_audit(
        db,
        action_type="kb_query",
        user=ctx,
        request={"query": body.query, "kb_ids": [str(k) for k in body.kb_ids]},
        response={
            "hit_status": result["hit_status"],
            "reason": result["reason"],
            "top_score": result["top_score"],
            "hits": len(result["chunks"]),
            "debug": result["debug"],
        },
    )
    await db.commit()
    return ok(result)


@router.get("/documents")
async def list_documents(
    kb_id: uuid.UUID | None = None,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    docs = await list_visible_documents(db, ctx)
    if kb_id:
        docs = [d for d in docs if d.kb_id == kb_id]
    kbs = {str(k.id): k.name for k in (await db.execute(select(KnowledgeBase))).scalars().all()}
    return ok([_doc_dict(d, kbs.get(str(d.kb_id))) for d in docs])


SESSION_ALLOWED_EXTS = {"txt", "md", "markdown", "csv", "pdf", "docx", "xlsx", "pptx"}
MAX_SESSION_FILE_BYTES = 20 * 1024 * 1024
MAX_SESSION_TEXT_CHARS = 20000


@router.post("/files/upload")
async def upload_session_file(
    file: UploadFile = File(...),
    ctx: UserContext = Depends(get_current_user),
):
    """会话 / 画布附件上传：解析为文本并返回，作为输入变量参与编排。"""
    name = file.filename or "attachment"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in SESSION_ALLOWED_EXTS:
        raise AppError(
            f"暂不支持该文件类型：{ext or '未知'}（支持 txt/md/csv/pdf/docx/xlsx/pptx）",
            code=400,
            status_code=400,
        )
    data = await file.read()
    if not data:
        raise AppError("文件为空", code=400, status_code=400)
    if len(data) > MAX_SESSION_FILE_BYTES:
        raise AppError("文件超过 20MB 限制", code=400, status_code=400)
    text = extract_text(ext, data)
    file_id = uuid.uuid4()
    storage.save(f"session/{ctx.id}/{file_id}.{ext}", data)
    truncated = len(text) > MAX_SESSION_TEXT_CHARS
    return ok(
        {
            "file_id": str(file_id),
            "name": name,
            "file_ext": ext,
            "size": len(data),
            "char_count": len(text),
            "truncated": truncated,
            "text": text[:MAX_SESSION_TEXT_CHARS],
        }
    )


@router.post("/documents")
async def upload_document(
    file: UploadFile = File(...),
    kb_id: str = Form(...),
    title: str = Form(...),
    classification: str = Form("internal"),
    folder_path: str = Form("/"),
    is_drawing: bool = Form(False),
    drawing_metadata: str = Form("{}"),
    process_text: str = Form(""),
    ctx: UserContext = Depends(require_roles("platform_admin", "developer", "dept_admin")),
    db: AsyncSession = Depends(get_db),
):
    try:
        kb_uuid = uuid.UUID(kb_id)
    except ValueError:
        raise AppError("知识库 ID 非法", code=400, status_code=400)
    kb = await db.get(KnowledgeBase, kb_uuid)
    if not kb:
        raise AppError("知识库不存在", code=404, status_code=404)

    data = await file.read()
    if len(data) > 200 * 1024 * 1024:
        raise AppError("单文件不得超过 200MB", code=400, status_code=400)

    ext = (file.filename or title).rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else "txt"
    object_key = f"kb/{kb_uuid}/{uuid.uuid4().hex}.{ext}"
    storage.save(object_key, data)
    file_hash = sha256_bytes(data)

    metadata: dict = {}
    try:
        metadata = json.loads(drawing_metadata or "{}")
    except json.JSONDecodeError:
        metadata = {}

    is_drawing = is_drawing or ext in DRAWING_EXTS
    if classification not in ("public", "internal", "confidential"):
        raise AppError("密级仅支持 public / internal / confidential", code=400, status_code=400)
    doc = Document(
        kb_id=kb_uuid,
        folder_path=folder_path or "/",
        title=title,
        file_ext=ext,
        object_key=object_key,
        file_hash=file_hash,
        version="v1.0",
        status="active",
        classification=classification,
        subsidiary_id=kb.subsidiary_id,
        dept_id=kb.dept_id,
        is_drawing=is_drawing,
        drawing_metadata=metadata,
        allow_download=classification != "confidential",
        uploaded_by=ctx.id,
    )
    db.add(doc)
    await db.flush()

    text = "" if is_drawing else extract_text(ext, data)
    if is_drawing:
        text = process_text or ""
    chunks = split_document(text, is_drawing=is_drawing, drawing_metadata=metadata)
    vectors = await embed_texts([c["content"] for c in chunks]) if chunks else []
    for i, ch in enumerate(chunks):
        segmented = segment_for_index(ch["content"])
        db.add(
            DocumentChunk(
                doc_id=doc.id,
                kb_id=kb_uuid,
                chunk_index=i,
                content=ch["content"],
                content_tsv=func.to_tsvector("simple", segmented),
                location_meta=ch["location_meta"],
                embedding=vectors[i],
                subsidiary_id=kb.subsidiary_id,
                dept_id=kb.dept_id,
                classification=classification,
                doc_status="active",
            )
        )
    await write_audit(
        db,
        action_type="kb_upload",
        user=ctx,
        target_id=str(doc.id),
        request={"title": title, "kb_id": kb_id, "classification": classification},
        response={"chunks": len(chunks), "is_drawing": is_drawing},
    )
    await db.commit()
    return ok({**_doc_dict(doc, kb.name), "chunks": len(chunks)}, message="已入库并完成切分索引")


@router.patch("/documents/{doc_id}/status")
async def update_status(
    doc_id: uuid.UUID,
    body: StatusBody,
    ctx: UserContext = Depends(require_roles("platform_admin", "developer", "dept_admin")),
    db: AsyncSession = Depends(get_db),
):
    doc = await db.get(Document, doc_id)
    if not doc or not can_access_document(ctx, doc):
        raise AppError("文档不存在", code=404, status_code=404)
    if body.status not in ("active", "deprecated"):
        raise AppError("状态仅支持 active / deprecated", code=400, status_code=400)
    doc.status = body.status
    chunks = (
        await db.execute(select(DocumentChunk).where(DocumentChunk.doc_id == doc_id))
    ).scalars().all()
    for c in chunks:
        c.doc_status = body.status
    await write_audit(
        db,
        action_type="kb_status_change",
        user=ctx,
        target_id=str(doc.id),
        request={"status": body.status},
        response={"title": doc.title},
    )
    await db.commit()
    return ok(_doc_dict(doc), message=f"已标记为 {body.status}")


@router.get("/documents/{doc_id}/preview")
async def preview(
    doc_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doc = await db.get(Document, doc_id)
    if not doc or not can_access_document(ctx, doc):
        # 无权或不存在的文档统一返回 404，不泄露存在性
        raise AppError("未找到该文档", code=404, status_code=404)

    text = ""
    if not doc.is_drawing:
        try:
            text = extract_text(doc.file_ext, storage.read(doc.object_key))
        except FileNotFoundError:
            text = ""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    await write_audit(
        db,
        action_type="doc_preview",
        user=ctx,
        target_id=str(doc.id),
        request={"title": doc.title},
        response={"classification": doc.classification},
    )
    await db.commit()
    return ok(
        {
            "document": _doc_dict(doc),
            "content": text[:20000],
            "watermark": {
                "name": ctx.name,
                "employee_no": ctx.employee_no,
                "timestamp": stamp,
                "text": f"{ctx.name} {ctx.employee_no} {stamp}",
            },
            "download_allowed": doc.allow_download and doc.classification != "confidential",
        }
    )


@router.get("/documents/{doc_id}/download")
async def download(
    doc_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doc = await db.get(Document, doc_id)
    if not doc or not can_access_document(ctx, doc):
        raise AppError("未找到该文档", code=404, status_code=404)
    if doc.classification == "confidential" or not doc.allow_download:
        await write_audit(
            db,
            action_type="doc_download",
            status="blocked",
            user=ctx,
            target_id=str(doc.id),
            request={"title": doc.title},
            response={"reason": "confidential_without_approval"},
        )
        await db.commit()
        raise AppError("该机密文档未获下载审批，仅支持带水印在线预览", code=403, status_code=403)
    await write_audit(
        db,
        action_type="doc_download",
        user=ctx,
        target_id=str(doc.id),
        request={"title": doc.title},
        response={"status": "signed"},
    )
    await db.commit()
    try:
        data = storage.read(doc.object_key)
    except Exception as exc:  # noqa: BLE001
        raise AppError("原文件不存在", code=404, status_code=404) from exc
    from urllib.parse import quote

    filename = quote(f"{doc.title}.{doc.file_ext}")
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.post("/documents/{doc_id}/request-download")
async def request_download(
    doc_id: uuid.UUID,
    ctx: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doc = await db.get(Document, doc_id)
    if not doc or not can_access_document(ctx, doc):
        raise AppError("未找到该文档", code=404, status_code=404)
    reviewers = (
        await db.execute(select(User).where(User.role.in_(("dept_admin", "platform_admin"))))
    ).scalars().all()
    for r in reviewers[:1] or []:
        db.add(
            InAppNotification(
                recipient_id=r.id,
                category="download_approval",
                ref_id=doc.id,
                title=f"机密文档下载审批：{doc.title}",
                payload={"doc_id": str(doc.id), "applicant": ctx.name, "employee_no": ctx.employee_no},
            )
        )
    await write_audit(
        db,
        action_type="doc_download_request",
        user=ctx,
        target_id=str(doc.id),
        request={"title": doc.title},
        response={"status": "pending_approval"},
    )
    await db.commit()
    return ok({"status": "pending_approval"}, message="已提交下载审批申请")


@router.get("/gaps")
async def list_gaps(
    ctx: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    stmt = select(KnowledgeGap).order_by(KnowledgeGap.created_at.desc()).limit(200)
    if ctx.role not in ("platform_admin", "developer", "dept_admin"):
        stmt = stmt.where(KnowledgeGap.asked_by == ctx.id)
    gaps = (await db.execute(stmt)).scalars().all()
    return ok(
        [
            {
                "id": str(g.id),
                "query_text": g.query_text,
                "reason": g.reason,
                "status": g.status,
                "asked_by": str(g.asked_by),
                "assignee_id": str(g.assignee_id) if g.assignee_id else None,
                "created_at": g.created_at.isoformat(),
            }
            for g in gaps
        ]
    )


@router.patch("/gaps/{gap_id}")
async def update_gap(
    gap_id: uuid.UUID,
    body: GapUpdate,
    ctx: UserContext = Depends(require_roles("platform_admin", "developer", "dept_admin")),
    db: AsyncSession = Depends(get_db),
):
    gap = await db.get(KnowledgeGap, gap_id)
    if not gap:
        raise AppError("缺口工单不存在", code=404, status_code=404)
    gap.status = body.status
    await db.commit()
    return ok({"id": str(gap.id), "status": gap.status})
