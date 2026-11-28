"""智能体工作室：workflows 独立表 + agents 编排字段

Revision ID: 0003_workflow_studio
Revises: 0002_chunk_tsv
Create Date: 2026-11-25

说明：
- workflows 独立建表，工作流可被多个智能体复用导入；
- agents 补充自主规划 / 对话流模式所需的人设、模型、知识库、开场白与绑定工作流字段。
"""
from __future__ import annotations

from alembic import op

revision = "0003_workflow_studio"
down_revision = "0002_chunk_tsv"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    bind.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS workflows (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            name VARCHAR(128) NOT NULL,
            description TEXT,
            dsl_json JSONB NOT NULL DEFAULT '{}'::JSONB,
            status VARCHAR(32) NOT NULL DEFAULT 'draft',
            owner_id UUID NOT NULL REFERENCES users(id),
            dept_id UUID REFERENCES organizations(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_workflows_dept_status ON workflows (dept_id, status)"
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_workflows_owner ON workflows (owner_id)"
    )
    bind.exec_driver_sql("DROP TRIGGER IF EXISTS trg_workflows_updated_at ON workflows")
    bind.exec_driver_sql(
        "CREATE TRIGGER trg_workflows_updated_at "
        "BEFORE UPDATE ON workflows FOR EACH ROW EXECUTE FUNCTION set_updated_at()"
    )

    bind.exec_driver_sql(
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS agent_mode VARCHAR(32) NOT NULL DEFAULT 'autonomous'"
    )
    bind.exec_driver_sql("ALTER TABLE agents ADD COLUMN IF NOT EXISTS system_prompt TEXT")
    bind.exec_driver_sql(
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS model_id VARCHAR(64) NOT NULL DEFAULT 'auto_route'"
    )
    bind.exec_driver_sql(
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS kb_ids JSONB NOT NULL DEFAULT '[]'::JSONB"
    )
    bind.exec_driver_sql("ALTER TABLE agents ADD COLUMN IF NOT EXISTS opening_statement TEXT")
    bind.exec_driver_sql(
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS icon VARCHAR(32) NOT NULL DEFAULT 'bot'"
    )
    bind.exec_driver_sql(
        "ALTER TABLE agents ADD COLUMN IF NOT EXISTS bound_workflow_id UUID "
        "REFERENCES workflows(id) ON DELETE SET NULL"
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_agents_bound_workflow ON agents (bound_workflow_id)"
    )
    # 存量数据：deep_agent 归入自主规划模式，其余保持工作流默认
    bind.exec_driver_sql(
        "UPDATE agents SET agent_mode = CASE WHEN mode = 'deep_agent' THEN 'autonomous' ELSE 'autonomous' END "
        "WHERE agent_mode IS NULL OR agent_mode = ''"
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("DROP INDEX IF EXISTS idx_agents_bound_workflow")
    bind.exec_driver_sql("ALTER TABLE agents DROP COLUMN IF EXISTS bound_workflow_id")
    bind.exec_driver_sql("ALTER TABLE agents DROP COLUMN IF EXISTS icon")
    bind.exec_driver_sql("ALTER TABLE agents DROP COLUMN IF EXISTS opening_statement")
    bind.exec_driver_sql("ALTER TABLE agents DROP COLUMN IF EXISTS kb_ids")
    bind.exec_driver_sql("ALTER TABLE agents DROP COLUMN IF EXISTS model_id")
    bind.exec_driver_sql("ALTER TABLE agents DROP COLUMN IF EXISTS system_prompt")
    bind.exec_driver_sql("ALTER TABLE agents DROP COLUMN IF EXISTS agent_mode")
    bind.exec_driver_sql("DROP TABLE IF EXISTS workflows")
