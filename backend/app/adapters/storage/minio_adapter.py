from __future__ import annotations

import io

from minio import Minio

from app.core.config import settings


class MinioStorageAdapter:
    """MinIO（S3 兼容）对象存储适配器：原文件统一入库，业务层只依赖 read/save。"""

    def __init__(self) -> None:
        self.client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=False,
        )
        self.bucket = settings.minio_bucket
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)

    def save(self, object_key: str, data: bytes) -> str:
        self.client.put_object(
            self.bucket, object_key, io.BytesIO(data), length=len(data),
            content_type="application/octet-stream",
        )
        return object_key

    def read(self, object_key: str) -> bytes:
        resp = self.client.get_object(self.bucket, object_key)
        try:
            return resp.read()
        finally:
            resp.close()
            resp.release_conn()

    def exists(self, object_key: str) -> bool:
        try:
            self.client.stat_object(self.bucket, object_key)
            return True
        except Exception:  # noqa: BLE001
            return False

    def path_of(self, object_key: str):  # noqa: ANN201
        raise NotImplementedError("MinIO 存储不提供本地路径，请使用 read()")
