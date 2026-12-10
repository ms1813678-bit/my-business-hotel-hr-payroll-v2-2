"""a cancelled payroll run stops holding its month

payroll_runs carried UNIQUE (period_start), and a cancelled run kept its row, so a cancelled November could never be
rebuilt: the month was lost for good, which is exactly what cancelling was added to prevent (Main, 10 Dec 2026,
measured). The uniqueness now applies to every run except a cancelled one, so the month is free again and the cancelled
row keeps its history.

Revision ID: 0152_run_month_partial_unique
Revises: 0151_debt_payment_reversal
"""
from alembic import op

revision = '0152_run_month_partial_unique'
down_revision = '0151_debt_payment_reversal'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE payroll_runs DROP CONSTRAINT IF EXISTS uq_payroll_runs_period_start")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_payroll_runs_period_start "
               "ON payroll_runs (period_start) WHERE status <> 'cancelled'")


def downgrade():
    # A month that now has both a cancelled run and a live one cannot satisfy the old constraint. The downgrade keeps
    # the live run and deletes the cancelled one, and the audit row that recorded the cancellation stays.
    op.execute("DELETE FROM payroll_runs WHERE status = 'cancelled'")
    op.execute("DROP INDEX IF EXISTS uq_payroll_runs_period_start")
    op.execute("ALTER TABLE payroll_runs ADD CONSTRAINT uq_payroll_runs_period_start UNIQUE (period_start)")
