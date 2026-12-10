"""用户生命周期：email 唯一索引 + last_login_at 登录时间

Revision ID: 0006_user_email_login
Revises: 0005_billing_metering
Create Date: 2026-12-11
"""

from alembic import op

revision = "0006_user_email_login"
down_revision = "0005_billing_metering"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(255) NULL"
    )
    bind.exec_driver_sql(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ NULL"
    )
    # 邮箱唯一索引（NULL 不参与唯一约束，历史数据兼容）
    bind.exec_driver_sql(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_email ON users (email)"
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("DROP INDEX IF EXISTS uq_users_email")
    bind.exec_driver_sql("ALTER TABLE users DROP COLUMN IF EXISTS last_login_at")
    bind.exec_driver_sql("ALTER TABLE users DROP COLUMN IF EXISTS email")
