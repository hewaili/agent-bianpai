from __future__ import annotations

import io
import re
from typing import Iterable


def _clean_cell(value: object) -> str:
    text = "" if value is None else str(value)
    return re.sub(r"\s+", " ", text).replace("|", "\\|").strip()


def rows_to_markdown(rows: Iterable[Iterable[object]]) -> str:
    """把二维行数据转成标准 Markdown 表格（表头 + 分隔行 + 数据行）。"""
    cleaned = [[_clean_cell(c) for c in row] for row in rows]
    cleaned = [r for r in cleaned if any(c for c in r)]
    if not cleaned:
        return ""
    width = max(len(r) for r in cleaned)
    normalized = [r + [""] * (width - len(r)) for r in cleaned]
    header = normalized[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]
    lines += ["| " + " | ".join(r) + " |" for r in normalized[1:]]
    return "\n".join(lines)


def _docx_to_markdown(data: bytes) -> str:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = docx.Document(io.BytesIO(data))
    parts: list[str] = []
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            para = Paragraph(child, document)
            text = para.text.strip()
            if not text:
                continue
            style = (para.style.name or "").lower() if para.style else ""
            if style.startswith("heading"):
                level = "".join(filter(str.isdigit, style)) or "1"
                parts.append("#" * min(int(level), 6) + " " + text)
            else:
                parts.append(text)
        elif tag == "tbl":
            table = Table(child, document)
            md = rows_to_markdown([[cell.text for cell in row.cells] for row in table.rows])
            if md:
                parts.append(md)
    return "\n\n".join(parts)


def _xlsx_to_markdown(data: bytes) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts: list[str] = []
    for ws in wb.worksheets:
        rows = [row for row in ws.iter_rows(values_only=True)]
        md = rows_to_markdown(rows)
        if md:
            parts.append(f"## 工作表：{ws.title}\n\n{md}")
    return "\n\n".join(parts)


def _pdf_to_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    parts: list[str] = []
    for idx, page in enumerate(reader.pages, 1):
        text = (page.extract_text() or "").strip()
        if text:
            parts.append(f"## 第 {idx} 页\n\n{text}")
    return "\n\n".join(parts)


def _pptx_to_text(data: bytes) -> str:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    parts: list[str] = []
    for idx, slide in enumerate(prs.slides, 1):
        texts = [
            shape.text.strip()
            for shape in slide.shapes
            if hasattr(shape, "text") and shape.text.strip()
        ]
        if texts:
            parts.append(f"## 第 {idx} 页\n\n" + "\n\n".join(texts))
    return "\n\n".join(parts)


def extract_text(file_ext: str, data: bytes) -> str:
    """本地解析为保留标题层级与 Markdown 表格的结构化文本（全离线）。"""
    ext = file_ext.lower().lstrip(".")
    try:
        if ext in ("txt", "md", "markdown", "csv"):
            return data.decode("utf-8", errors="ignore")
        if ext == "pdf":
            return _pdf_to_text(data)
        if ext == "docx":
            return _docx_to_markdown(data)
        if ext == "xlsx":
            return _xlsx_to_markdown(data)
        if ext == "pptx":
            return _pptx_to_text(data)
    except Exception as exc:  # noqa: BLE001
        print(f"[extract] 解析失败 {ext}: {exc}")
        return ""
    return ""
