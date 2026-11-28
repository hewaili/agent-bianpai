"""工作流测试集

Revision ID: 0004_workflow_test_sets
Revises: 0003_workflow_studio
Create Date: 2026-11-26

说明：测试集隶属于工作流，存开始节点变量键值对与预期关键词，随工作流级联删除。
"""
from __future__ import annotations

from alembic import op

revision = "0004_workflow_test_sets"
down_revision = "0003_workflow_studio"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS workflow_test_sets (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            workflow_id UUID NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
            name VARCHAR(100) NOT NULL,
            description TEXT,
            inputs_json JSONB NOT NULL DEFAULT '{}'::JSONB,
            expected_keywords JSONB NOT NULL DEFAULT '[]'::JSONB,
            created_by UUID NOT NULL REFERENCES users(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_wf_test_sets_workflow ON workflow_test_sets (workflow_id)"
    )
    bind.exec_driver_sql("DROP TRIGGER IF EXISTS trg_wf_test_sets_updated_at ON workflow_test_sets")
    bind.exec_driver_sql(
        "CREATE TRIGGER trg_wf_test_sets_updated_at "
        "BEFORE UPDATE ON workflow_test_sets FOR EACH ROW EXECUTE FUNCTION set_updated_at()"
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("DROP TABLE IF EXISTS workflow_test_sets")
