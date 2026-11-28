from __future__ import annotations

import re
from typing import Any

PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
ID_CARD_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CUSTOMER_CODE_RE = re.compile(r"\b(?:CUST|KH)[-_]?\d{4,10}\b", re.IGNORECASE)
BANK_CARD_RE = re.compile(r"(?<!\d)\d{16,19}(?!\d)")

DRAWING_NO_RE = re.compile(r"[A-Z]{2,4}-\d{4,6}-[A-Z0-9]+")
SENSITIVE_WORDS = (
    "机密",
    "绝密",
    "涉密",
    "图纸",
    "装配扭矩",
    "工艺参数",
    "配方",
    "核心算法",
    "客户合同",
    "薪酬",
)


def mask_text(text: str) -> str:
    """出云与审计入库前的统一 PII 脱敏。"""
    if not text:
        return text
    out = PHONE_RE.sub(lambda m: m.group(0)[:3] + "****" + m.group(0)[-4:], text)
    out = ID_CARD_RE.sub(lambda m: m.group(0)[:4] + "**********" + m.group(0)[-4:], out)
    out = EMAIL_RE.sub(lambda m: m.group(0).split("@")[0][:1] + "***@" + m.group(0).split("@")[1], out)
    out = CUSTOMER_CODE_RE.sub("CUST-***", out)
    out = BANK_CARD_RE.sub(lambda m: m.group(0)[:4] + "****" + m.group(0)[-4:], out)
    return out


def mask_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return mask_text(obj)
    if isinstance(obj, dict):
        return {k: mask_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [mask_obj(v) for v in obj]
    return obj


def contains_sensitive(text: str) -> bool:
    if not text:
        return False
    if DRAWING_NO_RE.search(text):
        return True
    return any(w in text for w in SENSITIVE_WORDS)
