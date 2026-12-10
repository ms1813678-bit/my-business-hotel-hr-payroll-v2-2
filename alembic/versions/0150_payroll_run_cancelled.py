"""let a payroll run be cancelled

A run created for a month with nobody in service could be created but never approved, closed, reopened or deleted, and
the later-month guard then refused every month after it: the hotel needed a database to get out (Main, 10 Dec 2026).
Cancelling is the way out, so the status constraint now accepts it. Nothing is deleted: the row keeps its figures and
the audit row carries the reason.

Revision ID: 0150_payroll_run_cancelled
Revises: 0149_sync_refused_any_reason
"""
from alembic import op

revision = '0150_payroll_run_cancelled'
down_revision = '0149_sync_refused_any_reason'
branch_labels = None
depends_on = None

WIDER = "status IN ('draft', 'approved', 'closed', 'reopened', 'cancelled')"
OLD = "status IN ('draft', 'approved', 'closed', 'reopened')"


def upgrade():
    op.execute("ALTER TABLE payroll_runs DROP CONSTRAINT IF EXISTS ck_payroll_runs_status")
    op.execute("ALTER TABLE payroll_runs ADD CONSTRAINT ck_payroll_runs_status CHECK (%s)" % WIDER)


def downgrade():
    # A cancelled run cannot satisfy the old constraint. The downgrade deletes it rather than failing on a real
    # database, and the audit row that recorded the cancellation stays, so the reason is not lost.
    op.execute("DELETE FROM payroll_runs WHERE status = 'cancelled'")
    op.execute("ALTER TABLE payroll_runs DROP CONSTRAINT IF EXISTS ck_payroll_runs_status")
    op.execute("ALTER TABLE payroll_runs ADD CONSTRAINT ck_payroll_runs_status CHECK (%s)" % OLD)
