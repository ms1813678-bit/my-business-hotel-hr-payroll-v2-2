"""A recorded leave amount owed and not paid: information for the owner, never a calculation.

Main's queue item 5 (8 Dec 2026). Read-only in the program: nothing pays it, deducts it, or feeds it into a balance,
a payroll run or a clearance. A separate migration because a migration already applied is never edited.
"""
from alembic import op

revision = '0132_employee_unpaid_accruals'
down_revision = '0131_employee_leave_flags'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS employee_unpaid_accruals (
            id SERIAL PRIMARY KEY,
            employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
            leave_year INTEGER NOT NULL,
            days_numerator BIGINT NOT NULL,
            days_denominator BIGINT NOT NULL,
            amount NUMERIC(12, 2) NOT NULL,
            reason TEXT NOT NULL,
            recorded_by VARCHAR(80) NOT NULL,
            recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_unpaid_accrual_year CHECK (leave_year BETWEEN 1 AND 9999),
            CONSTRAINT ck_unpaid_accrual_days_positive CHECK (days_numerator > 0 AND days_denominator > 0),
            CONSTRAINT ck_unpaid_accrual_amount_nonnegative CHECK (amount >= 0),
            CONSTRAINT ck_unpaid_accrual_reason CHECK (length(trim(reason)) > 0)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_employee_unpaid_accruals_employee_id ON employee_unpaid_accruals (employee_id)")


def downgrade():
    op.execute("DROP TABLE IF EXISTS employee_unpaid_accruals")
