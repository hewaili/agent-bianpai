from __future__ import annotations

import hashlib
from pathlib import Path

from app.core.config import settings


class LocalStorageAdapter:
    """本地对象存储适配器（开发默认）。

    生产可通过配置切换 MinIO（S3 兼容），业务代码只依赖 save/read/exists。
    """

    def __init__(self) -> None:
        self.root = settings.storage_path
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, object_key: str, data: bytes) -> str:
        path = self.root / object_key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return object_key

    def read(self, object_key: str) -> bytes:
        return (self.root / object_key).read_bytes()

    def exists(self, object_key: str) -> bool:
        return (self.root / object_key).exists()

    def path_of(self, object_key: str) -> Path:
        return self.root / object_key


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


storage = LocalStorageAdapter()
