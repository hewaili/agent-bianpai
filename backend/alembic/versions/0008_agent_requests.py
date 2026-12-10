"""市场需求闭环：agent_requests + agent_request_votes（心愿单 / 反馈 / +1 附议）

Revision ID: 0008_agent_requests
Revises: 0007_market_feedback
Create Date: 2026-12-11
"""

from alembic import op

revision = "0008_agent_requests"
down_revision = "0007_market_feedback"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS agent_requests (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            request_type VARCHAR(32) NOT NULL,
            title VARCHAR(120) NOT NULL,
            description TEXT NULL,
            scope VARCHAR(16) NOT NULL DEFAULT 'subsidiary',
            subsidiary_id UUID NULL,
            target_agent_id UUID NULL REFERENCES agents(id) ON DELETE SET NULL,
            submitter_id UUID NOT NULL,
            assignee_id UUID NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'open',
            reply_note TEXT NULL,
            vote_count INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_agent_requests_type ON agent_requests (request_type)"
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_agent_requests_subsidiary ON agent_requests (subsidiary_id)"
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_agent_requests_submitter ON agent_requests (submitter_id)"
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_agent_requests_hot ON agent_requests (vote_count DESC, created_at DESC)"
    )
    bind.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS agent_request_votes (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            request_id UUID NOT NULL REFERENCES agent_requests(id) ON DELETE CASCADE,
            user_id UUID NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_request_vote_once UNIQUE (request_id, user_id)
        )
        """
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_request_votes_request ON agent_request_votes (request_id)"
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("DROP TABLE IF EXISTS agent_request_votes")
    bind.exec_driver_sql("DROP TABLE IF EXISTS agent_requests")
