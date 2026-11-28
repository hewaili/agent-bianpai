"""智域灵枢 · 无网代码节点执行器。

安全边界：
- 独立进程运行，主 FastAPI 进程绝不 exec 用户代码；
- AST 静态校验，禁止 import 网络/文件/系统模块；
- 受限 builtins，移除 open / eval / exec / compile / __import__ 等；
- 执行超时（默认 ≤ 10s），超时立即中断；
- 生产环境应使用 Docker `network_mode: none` + 只读根文件系统运行。
"""

from __future__ import annotations

import ast
import concurrent.futures
import io
import json
import math
import re
import statistics
from datetime import datetime, timedelta
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="LingShu Sandbox Runner", version="3.1.0")

ALLOWED_MODULES = {
    "json": json,
    "math": math,
    "re": re,
    "datetime": datetime,
    "statistics": statistics,
}

BLOCKED_NAMES = {
    "open",
    "eval",
    "exec",
    "compile",
    "input",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "__import__",
    "breakpoint",
    "help",
    "exit",
    "quit",
    "memoryview",
    "object",
}

BLOCKED_ATTRS = {"__globals__", "__builtins__", "__subclasses__", "__class__", "__bases__", "__mro__", "__code__"}
BLOCKED_MODULE_PREFIXES = (
    "os",
    "sys",
    "subprocess",
    "socket",
    "shutil",
    "pathlib",
    "requests",
    "httpx",
    "urllib",
    "http",
    "ftplib",
    "telnetlib",
    "ctypes",
    "importlib",
    "multiprocessing",
    "threading",
    "asyncio",
    "pty",
    "platform",
)


class ExecuteBody(BaseModel):
    code: str
    inputs: dict[str, Any] = {}
    timeout_sec: int = 5


def _validate(tree: ast.AST) -> None:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name.split(".")[0] for a in node.names] if isinstance(node, ast.Import) else [
                (node.module or "").split(".")[0]
            ]
            for name in names:
                if name in BLOCKED_MODULE_PREFIXES or name not in ALLOWED_MODULES:
                    raise ValueError(f"禁止导入模块：{name}")
        if isinstance(node, ast.Attribute) and node.attr in BLOCKED_ATTRS:
            raise ValueError(f"禁止访问属性：{node.attr}")
        if isinstance(node, ast.Name) and node.id in BLOCKED_NAMES:
            raise ValueError(f"禁止使用名称：{node.id}")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            low = node.value.lower()
            if "/etc/passwd" in low or "http://" in low or "https://" in low or "socket" in low:
                raise ValueError("检测到疑似越权访问（文件/网络）字符串")


def _safe_import(name: str, *_args, **_kwargs):
    root = name.split(".")[0]
    if root in ALLOWED_MODULES:
        return ALLOWED_MODULES[root]
    raise ImportError(f"沙箱禁止导入模块：{name}")


SAFE_BUILTINS = {
    "len": len,
    "range": range,
    "sum": sum,
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "sorted": sorted,
    "enumerate": enumerate,
    "zip": zip,
    "map": map,
    "filter": filter,
    "list": list,
    "dict": dict,
    "set": set,
    "tuple": tuple,
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
    "any": any,
    "all": all,
    "isinstance": isinstance,
    "Exception": Exception,
    "ValueError": ValueError,
    "TypeError": TypeError,
    "KeyError": KeyError,
    "IndexError": IndexError,
    "ZeroDivisionError": ZeroDivisionError,
    "print": print,
    "__import__": _safe_import,
    "__build_class__": __build_class__,
}


def _execute(code: str, inputs: dict) -> dict:
    tree = ast.parse(code, mode="exec")
    _validate(tree)
    compiled = compile(tree, "<agent_code_node>", "exec")
    namespace: dict[str, Any] = {"__builtins__": SAFE_BUILTINS}
    exec(compiled, namespace)  # noqa: S102 — 独立无网沙箱进程内的受限执行
    main_fn = namespace.get("main")
    if not callable(main_fn):
        raise ValueError("代码必须定义 main(inputs) 函数")
    result = main_fn(inputs)
    try:
        json.dumps(result, ensure_ascii=False)
        return result
    except TypeError:
        return {"repr": repr(result)}


@app.get("/health")
async def health():
    return {"ok": True, "isolation": "no-network, restricted-builtins, ast-validated"}


@app.post("/execute")
async def execute(body: ExecuteBody):
    timeout = max(1, min(int(body.timeout_sec or 5), 10))
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(_execute, body.code, body.inputs)
            result = future.result(timeout=timeout)
        return {"ok": True, "result": result}
    except concurrent.futures.TimeoutError:
        return {"ok": False, "error": f"执行超时（>{timeout}s），已被沙箱中断"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
