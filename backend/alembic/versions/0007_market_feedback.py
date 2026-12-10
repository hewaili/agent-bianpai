"""市场评价：market_feedbacks 评分评论表（MK-09）

Revision ID: 0007_market_feedback
Revises: 0006_user_email_login
Create Date: 2026-12-11
"""

from alembic import op

revision = "0007_market_feedback"
down_revision = "0006_user_email_login"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS market_feedbacks (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id UUID NOT NULL REFERENCES marketplace_items(id) ON DELETE CASCADE,
            user_id UUID NOT NULL REFERENCES users(id),
            rating INTEGER NOT NULL,
            comment TEXT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_feedback_once UNIQUE (item_id, user_id),
            CONSTRAINT ck_feedback_rating CHECK (rating BETWEEN 1 AND 5)
        )
        """
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_feedback_item ON market_feedbacks (item_id, created_at DESC)"
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("DROP TABLE IF EXISTS market_feedbacks")
