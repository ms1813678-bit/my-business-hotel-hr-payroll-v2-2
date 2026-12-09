"""One ledger row per leave request, type and earning year (review of 0140, 9 Dec 2026).

0140 let a leave row carry an earning year, but the unique key on (leave_record_id, transaction_type) still allowed
only one row per request and type, so the second row of a request that crosses the year boundary was refused on a real
database: `duplicate key value violates unique constraint uq_leave_balance_transaction_record_type`. The key now
includes the earning year, with `coalesce(earning_year, 0)` so a row without a year keeps its own key exactly as
before, and the constraint that said "one row per request" now says "one row per request, type and year".
"""
from alembic import op

revision = '0142_leave_ledger_year_key'
down_revision = '0141_sick_no_balance'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint('uq_leave_balance_transaction_record_type', 'leave_balance_transactions', type_='unique')
    op.execute(
        "CREATE UNIQUE INDEX uq_leave_balance_transaction_record_year "
        "ON leave_balance_transactions (leave_record_id, transaction_type, coalesce(earning_year, 0))"
    )


def downgrade():
    op.drop_index('uq_leave_balance_transaction_record_year', table_name='leave_balance_transactions')
    op.create_unique_constraint('uq_leave_balance_transaction_record_type', 'leave_balance_transactions',
                                ['leave_record_id', 'transaction_type'])
