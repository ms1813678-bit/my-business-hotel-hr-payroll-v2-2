"""Release the installments an old reopen marked reversed.

No money moves and no figure is recalculated. A payroll reopen used to mark the run's applied installments `reversed`,
and since 9 Dec 2026 a reversed installment is not due, so those rows would never be collected again and the balance
would keep showing money nobody collects. They are identified by the reference the reopen wrote and put back to
`scheduled` with `reversed_at` cleared. A reversed row with any other reference is a real return or a cancellation and
is left exactly as it is. `reversed` stays a valid status: the state has to remain representable for a genuine return.
"""
from alembic import op

revision = '0133_release_reopened'
down_revision = '0132_employee_unpaid_accruals'
branch_labels = None
depends_on = None

def upgrade():
    # exec_driver_sql with the % doubled, not op.execute: op.execute wraps the statement in sa.text() and reads
    # %:reopened as a bind parameter, and psycopg reads a bare % as a placeholder. The doubled % reaches PostgreSQL as
    # the LIKE wildcard.
    op.get_bind().exec_driver_sql(
        "UPDATE advance_installments SET status = 'scheduled', reversed_at = NULL "
        "WHERE status = 'reversed' AND reversal_reference LIKE 'payroll-run:%%:reopened-by:%%'")


def downgrade():
    # A released row cannot be told apart from an installment that was never reversed, and putting a due installment
    # back to `reversed` would take money the hotel is owed off the schedule. Refuse while any such row exists, and
    # reverse cleanly on a database where there is nothing to guess about.
    released = op.get_bind().exec_driver_sql(
        "SELECT count(*) FROM advance_installments "
        "WHERE status = 'scheduled' AND reversal_reference LIKE 'payroll-run:%%:reopened-by:%%'").scalar()
    if released:
        raise RuntimeError(
            f'Refusing to reverse the release of {released} reopened installment(s): once released they cannot be '
            'told apart from installments that were never reversed, and reversing them would take money the hotel is '
            'owed off the schedule.')
