"""initial schema v3.1 (17 tables + pgvector)

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-23
"""
from __future__ import annotations

from alembic import op

from app.core.database import Base
import app.db.models  # noqa: F401

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"')
    bind.exec_driver_sql('CREATE EXTENSION IF NOT EXISTS "vector"')
    bind.exec_driver_sql('CREATE EXTENSION IF NOT EXISTS "pg_trgm"')
    Base.metadata.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind(), checkfirst=True)
