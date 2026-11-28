from __future__ import annotations

from app.core.config import settings

from .local import LocalStorageAdapter, sha256_bytes

__all__ = ["storage", "sha256_bytes", "LocalStorageAdapter"]


def _build_storage():
    if settings.storage_backend.lower() == "minio":
        try:
            from .minio_adapter import MinioStorageAdapter

            adapter = MinioStorageAdapter()
            print(f"[storage] MinIO 已连接：{settings.minio_endpoint}/{settings.minio_bucket}")
            return adapter
        except Exception as exc:  # noqa: BLE001
            print(f"[storage] MinIO 不可用，回退本地存储：{exc}")
    return LocalStorageAdapter()


storage = _build_storage()
