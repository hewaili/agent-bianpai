"""企业分词与全文索引文本构造（全离线，启动时加载自定义词典）。"""

from __future__ import annotations

import re
from pathlib import Path

import jieba

DICT_PATH = Path(__file__).with_name("enterprise_dict.txt")

# 企业场景停用词（仅用于全文查询与 Mock 精排，不影响向量原文）
STOPWORDS = {
    "的", "了", "和", "与", "及", "或", "是", "在", "对", "为", "从", "到", "有", "无",
    "请", "问", "我", "你", "他", "她", "它", "这", "那", "什么", "多少", "如何", "怎么",
    "是否", "以及", "相关", "资料", "一下", "一个", "可以", "需要", "关于", "这个", "那个",
}

_CODE_RE = re.compile(r"[A-Z]{2,4}-\d{4,6}-[A-Z0-9]+")
_TOKEN_CLEAN_RE = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff_\-]")


def _bootstrap_dict() -> None:
    """启动时加载企业自定义词典，保护图号、型号等专有词不被切碎。"""
    if DICT_PATH.exists():
        jieba.load_userdict(str(DICT_PATH))
    for code in ("HX-2048-A1", "RV-3200-2026-A01", "RV-3200", "HT-2026-014", "KH-2026-001"):
        jieba.add_word(code, freq=20000, tag="nz")


_bootstrap_dict()


def _valid_token(token: str) -> bool:
    return bool(token.strip()) and bool(re.search(r"[0-9A-Za-z\u4e00-\u9fff]", token))


def _normalize_code(token: str) -> str:
    """PostgreSQL 解析器会把 '-' 和 '_' 都当分隔符；去掉连接符以保持图号为单一词元。"""
    if _CODE_RE.fullmatch(token):
        return token.replace("-", "").replace("_", "")
    return token


def segment_for_index(text: str) -> str:
    """全文支路写入用：jieba.cut_for_search 后空格拼接（绝不用于 Embedding）。"""
    tokens = [t for t in jieba.cut_for_search(text or "") if _valid_token(t)]
    return " ".join(_normalize_code(t) for t in tokens)


def query_tokens(text: str) -> list[str]:
    """查询分词：去停用词，并强制保留图号/型号编码。"""
    tokens = [t for t in jieba.cut(text or "") if _valid_token(t) and t not in STOPWORDS]
    codes = _CODE_RE.findall(text or "")
    for code in codes:
        if code not in tokens:
            tokens.append(code)
    # 去重且保序
    return list(dict.fromkeys(tokens))


def segment_for_tsquery(text: str) -> str:
    """构造 to_tsquery('simple', ...) 的查询串（图号去连接符，避免被解析器切碎）。"""
    raw_codes = _CODE_RE.findall(text or "")
    codes = [_normalize_code(c) for c in raw_codes]
    code_parts: set[str] = set()
    for code in raw_codes:
        code_parts.update(part.lower() for part in re.split(r"[-_]", code) if part)
    cleaned: list[str] = []
    for token in query_tokens(text):
        lowered = token.lower()
        if lowered in code_parts or token in ("-", "_"):
            continue
        token = _TOKEN_CLEAN_RE.sub("", token).strip()
        if token:
            cleaned.append(token)
    cleaned.extend(reversed(codes))
    return " & ".join(f"'{t}'" for t in dict.fromkeys(cleaned))


def query_terms(text: str) -> set[str]:
    return {t.lower() for t in query_tokens(text)}


def contains_code(content: str) -> bool:
    return bool(_CODE_RE.search(content or ""))
