"""文档切片管线：保留标题层级与 Markdown 表格，禁止使用 tiktoken。"""

from __future__ import annotations

import re
from typing import Any

from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from app.modules.dms_kb.text_index import segment_for_index

HEADERS_TO_SPLIT = [("#", "h1"), ("##", "h2"), ("###", "h3"), ("####", "h4")]

# 至少两行连续以 | 开头，视为一个 Markdown 表格块
TABLE_BLOCK_RE = re.compile(r"(?:^\|.*\|[ \t]*\r?\n?){2,}", re.MULTILINE)
PLACEHOLDER_RE = re.compile(r"__LS_TABLE_(\d+)__")

# 必须使用默认字符长度 len（禁止 from_tiktoken_encoder，防止断网下载词表）
_text_splitter = RecursiveCharacterTextSplitter(
    chunk_size=500,
    chunk_overlap=80,
    separators=["\n\n", "\n", "。", "；", "，", " "],
    length_function=len,
    keep_separator=False,
)
_header_splitter = MarkdownHeaderTextSplitter(
    headers_to_split_on=HEADERS_TO_SPLIT, strip_headers=True
)

DRAWING_LABELS = {
    "drawing_no": "图号",
    "model": "适用机型",
    "phase": "工艺阶段",
    "applicable_machine": "适用机型",
    "process_card": "关联工艺卡",
    "material": "材料",
    "classification": "密级",
}


def build_drawing_markdown(metadata: dict[str, Any], process_text: str = "") -> str:
    """图纸不解析 CAD 几何：把元数据 + 配套工艺说明拼成结构化 Markdown。"""
    lines = ["# 工程图纸元数据"]
    for key, value in (metadata or {}).items():
        if value in (None, "", [], {}):
            continue
        label = DRAWING_LABELS.get(key, key)
        lines.append(f"- {label}：{value}")
    if process_text.strip():
        lines += ["", "## 配套工艺说明", "", process_text.strip()]
    return "\n".join(lines)


def _protect_tables(text: str) -> tuple[str, dict[str, str]]:
    tables: dict[str, str] = {}

    def _replace(match: re.Match[str]) -> str:
        key = f"__LS_TABLE_{len(tables)}__"
        tables[key] = match.group(0).strip("\n")
        return f"\n\n{key}\n\n"

    return TABLE_BLOCK_RE.sub(_replace, text), tables


def _table_chunk(key: str, table: str, prefix: str, headers: dict, index: int) -> dict:
    body = table.strip()
    content = f"{prefix}\n\n{body}" if prefix else body
    return {
        "content": content,
        "location_meta": {
            "headers": headers,
            "section": prefix or "表格",
            "page": index + 1,
            "chunk": index,
            "is_table": True,
            "table_key": key,
        },
    }


def split_document(
    text: str,
    *,
    is_drawing: bool = False,
    drawing_metadata: dict[str, Any] | None = None,
) -> list[dict]:
    """返回切片列表：content 保留章节路径与完整表格，location_meta 冗余定位信息。"""
    source = (
        build_drawing_markdown(drawing_metadata or {}, text)
        if is_drawing
        else (text or "")
    )
    source = re.sub(r"\r\n", "\n", source).strip()
    if not source:
        return []

    protected, tables = _protect_tables(source)
    header_docs = _header_splitter.split_text(protected)

    chunks: list[dict] = []
    for doc in header_docs:
        headers = {k: v for k, v in (doc.metadata or {}).items() if v}
        prefix = " > ".join(headers.get(k, "") for k in ("h1", "h2", "h3", "h4") if headers.get(k))
        body = doc.page_content.strip()
        if not body:
            continue

        # 表格整块保留：占位符两侧的正文再按 500/80 递归切分
        cursor = 0
        segments: list[tuple[str, bool]] = []
        for match in PLACEHOLDER_RE.finditer(body):
            normal = body[cursor : match.start()].strip()
            if normal:
                segments.append((normal, False))
            segments.append((match.group(0), True))
            cursor = match.end()
        tail = body[cursor:].strip()
        if tail:
            segments.append((tail, False))
        if not segments:
            segments = [(body, False)]

        for segment, is_table in segments:
            if is_table:
                table_key = segment.strip()
                table_text = tables.get(table_key, "")
                if table_text:
                    chunks.append(_table_chunk(table_key, table_text, prefix, headers, len(chunks)))
                continue
            for piece in _text_splitter.split_text(segment):
                piece = piece.strip()
                if not piece:
                    continue
                content = f"{prefix}\n\n{piece}" if prefix else piece
                chunks.append(
                    {
                        "content": content,
                        "location_meta": {
                            "headers": headers,
                            "section": prefix or "正文",
                            "page": len(chunks) + 1,
                            "chunk": len(chunks),
                            "is_table": False,
                        },
                    }
                )

    # 兜底：没有任何标题/表格时也能切出正文
    if not chunks and source.strip():
        for piece in _text_splitter.split_text(source):
            if piece.strip():
                chunks.append(
                    {
                        "content": piece.strip(),
                        "location_meta": {"section": "正文", "chunk": len(chunks), "page": len(chunks) + 1},
                    }
                )
    return chunks


def build_index_payloads(chunks: list[dict]) -> tuple[list[str], list[str]]:
    """返回（向量原文列表, 全文分词文本列表）；向量侧严禁使用分词结果。"""
    contents = [c["content"] for c in chunks]
    segmented = [segment_for_index(c) for c in contents]
    return contents, segmented
