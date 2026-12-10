"""a cancelled payroll run stops holding its month

payroll_runs carried UNIQUE (period_start), and a cancelled run kept its row, so a cancelled November could never be
rebuilt: the month was lost for good, which is exactly what cancelling was added to prevent (Main, 10 Dec 2026,
measured). The uniqueness now applies to every run except a cancelled one, so the month is free again and the cancelled
row keeps its history.

Revision ID: 0152_run_month_partial_unique
Revises: 0151_debt_payment_reversal
"""
import logging

from alembic import op

log = logging.getLogger("alembic.runtime.migration")

revision = '0152_run_month_partial_unique'
down_revision = '0151_debt_payment_reversal'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE payroll_runs DROP CONSTRAINT IF EXISTS uq_payroll_runs_period_start")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_payroll_runs_period_start "
               "ON payroll_runs (period_start) WHERE status <> 'cancelled'")


def downgrade():
    # A month that now has both a cancelled run and a live one cannot satisfy the old constraint, so the cancelled
    # row goes - and it goes BEFORE the full constraint is restored, because a downgrade runs in reverse order: at
    # this moment 0150 (which deletes the same rows) has not run yet, and restoring the constraint first would raise a
    # unique violation from inside the migration on any database where a run was ever cancelled (review, 10 Dec 2026).
    # Its items and their payments go with it: a cancelled run created through the app holds items, and the foreign
    # keys are RESTRICT. The audit row that recorded the cancellation stays, so the log still says what happened.
    conn = op.get_bind()
    cancelled = [row[0] for row in conn.exec_driver_sql(
        "SELECT id FROM payroll_runs WHERE status = 'cancelled'").fetchall()]
    if cancelled:
        log.info("0152 downgrade: removing %d cancelled payroll run(s) and their items", len(cancelled))
        conn.exec_driver_sql(
            "DELETE FROM payroll_payments WHERE payroll_item_id IN "
            "(SELECT id FROM payroll_items WHERE payroll_run_id IN "
            "(SELECT id FROM payroll_runs WHERE status = 'cancelled'))")
        conn.exec_driver_sql(
            "DELETE FROM payroll_items WHERE payroll_run_id IN "
            "(SELECT id FROM payroll_runs WHERE status = 'cancelled')")
        conn.exec_driver_sql("DELETE FROM payroll_runs WHERE status = 'cancelled'")
    op.execute("DROP INDEX IF EXISTS uq_payroll_runs_period_start")
    op.execute("ALTER TABLE payroll_runs ADD CONSTRAINT uq_payroll_runs_period_start UNIQUE (period_start)")
