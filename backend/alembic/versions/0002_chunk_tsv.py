"""document_chunks 增加全文检索列与索引

Revision ID: 0002_chunk_tsv
Revises: 0001_initial
Create Date: 2026-11-23
"""
from __future__ import annotations

from alembic import op

revision = "0002_chunk_tsv"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql('CREATE EXTENSION IF NOT EXISTS "pg_trgm"')
    bind.exec_driver_sql(
        "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS content_tsv TSVECTOR"
    )
    # 全文（simple 配置 + jieba 预分词）GIN 索引
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_chunks_tsv ON document_chunks USING gin (content_tsv)"
    )
    # 保留向量 HNSW 与 pg_trgm、权限过滤索引
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_chunks_embedding "
        "ON document_chunks USING hnsw (embedding vector_cosine_ops)"
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_chunks_content_trgm "
        "ON document_chunks USING gin (content gin_trgm_ops)"
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_chunks_acl "
        "ON document_chunks (subsidiary_id, dept_id, classification, doc_status)"
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("DROP INDEX IF EXISTS idx_chunks_tsv")
    bind.exec_driver_sql("ALTER TABLE document_chunks DROP COLUMN IF EXISTS content_tsv")
