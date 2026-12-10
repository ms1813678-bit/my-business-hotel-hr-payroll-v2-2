"""store the rate in force on each day payroll charged for

Revision ID: 0148_payroll_item_day_rates
Revises: 0147_employee_basic_nonnegative
"""
from alembic import op

revision = '0148_payroll_item_day_rates'
down_revision = '0147_employee_basic_nonnegative'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS payroll_item_day_rates (
            payroll_item_id INTEGER NOT NULL REFERENCES payroll_items(id) ON DELETE CASCADE,
            work_date DATE NOT NULL,
            kind VARCHAR(20) NOT NULL,
            rate NUMERIC(12, 4) NOT NULL,
            quantity NUMERIC(10, 4) NOT NULL,
            CONSTRAINT pk_payroll_item_day_rates PRIMARY KEY (payroll_item_id, work_date, kind),
            CONSTRAINT ck_payroll_item_day_rates_kind CHECK (kind IN ('absence', 'lateness', 'early_leave')),
            CONSTRAINT ck_payroll_item_day_rates_rate CHECK (rate >= 0),
            CONSTRAINT ck_payroll_item_day_rates_quantity CHECK (quantity >= 0)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_payroll_item_day_rates_item "
               "ON payroll_item_day_rates (payroll_item_id)")


def downgrade():
    op.execute("DROP TABLE IF EXISTS payroll_item_day_rates")
