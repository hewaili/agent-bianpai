"""Token 计量与部门预算

Revision ID: 0005_billing_metering
Revises: 0004_workflow_test_sets
Create Date: 2026-12-10

说明：
- 新增 model_pricing（模型单价，元/千Token）与 dept_budgets（部门月度预算）两张表；
- audit_logs 补齐 total_tokens / model_name / estimated_cost_cny 计量列，
  并为按月按部门聚合补 (dept_id, created_at) 复合索引；
- 预置常用模型默认单价（本地免费、云端参考价），幂等可重复执行。
"""
from __future__ import annotations

from alembic import op

revision = "0005_billing_metering"
down_revision = "0004_workflow_test_sets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS model_pricing (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            model_name VARCHAR(128) NOT NULL,
            provider VARCHAR(32) NOT NULL DEFAULT 'local',
            input_price_per_1k NUMERIC(10, 6) NOT NULL DEFAULT 0,
            output_price_per_1k NUMERIC(10, 6) NOT NULL DEFAULT 0,
            currency VARCHAR(8) NOT NULL DEFAULT 'CNY',
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    bind.exec_driver_sql(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_model_pricing_name ON model_pricing (model_name)"
    )
    bind.exec_driver_sql(
        "CREATE TRIGGER trg_model_pricing_updated_at "
        "BEFORE UPDATE ON model_pricing FOR EACH ROW EXECUTE FUNCTION set_updated_at()"
    )

    bind.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS dept_budgets (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            subsidiary_id UUID REFERENCES organizations(id),
            dept_id UUID NOT NULL REFERENCES organizations(id),
            month VARCHAR(7) NOT NULL,
            budget_limit_cny NUMERIC(12, 2) NOT NULL DEFAULT 0,
            alert_threshold_pct INTEGER NOT NULL DEFAULT 80,
            is_hard_block BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_dept_budget_month UNIQUE (dept_id, month)
        )
        """
    )
    bind.exec_driver_sql(
        "CREATE TRIGGER trg_dept_budgets_updated_at "
        "BEFORE UPDATE ON dept_budgets FOR EACH ROW EXECUTE FUNCTION set_updated_at()"
    )

    bind.exec_driver_sql(
        "ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS total_tokens INT NOT NULL DEFAULT 0"
    )
    bind.exec_driver_sql(
        "ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS model_name VARCHAR(128)"
    )
    bind.exec_driver_sql(
        "ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS estimated_cost_cny NUMERIC(12, 6) "
        "NOT NULL DEFAULT 0"
    )
    bind.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_audit_dept_month "
        "ON audit_logs (dept_id, created_at DESC)"
    )

    # 幂等预置常用模型默认单价（元/千Token；本地部署模型默认免费）
    bind.exec_driver_sql(
        """
        INSERT INTO model_pricing (model_name, provider, input_price_per_1k, output_price_per_1k)
        VALUES
            ('qwen2.5:14b',    'ollama', 0,       0),
            ('qwen3.5:4b',     'ollama', 0,       0),
            ('deepseek-chat',  'deepseek', 0.002, 0.008),
            ('qwen-plus',      'qwen',    0.0008, 0.002),
            ('gpt-4o-mini',    'openai',  0.00105, 0.0042)
        ON CONFLICT (model_name) DO NOTHING
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("ALTER TABLE audit_logs DROP COLUMN IF EXISTS estimated_cost_cny")
    bind.exec_driver_sql("ALTER TABLE audit_logs DROP COLUMN IF EXISTS model_name")
    bind.exec_driver_sql("ALTER TABLE audit_logs DROP COLUMN IF EXISTS total_tokens")
    bind.exec_driver_sql("DROP INDEX IF EXISTS idx_audit_dept_month")
    bind.exec_driver_sql("DROP TABLE IF EXISTS dept_budgets")
    bind.exec_driver_sql("DROP TABLE IF EXISTS model_pricing")
