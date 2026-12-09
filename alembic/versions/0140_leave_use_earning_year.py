"""A day of leave carries its earning year, so a request across the year boundary writes one row per year (Main).

`ck_leave_ledger_source_identity` allowed `earning_year` only on rows that also carried a source identity
(`source_operation_key`, `source_digest`, `released_on`), which is the shape of an imported or carried row. The
hotel's own `leave_use` and `leave_reversal` rows have no source identity, so the year close could not tell which year
a day of leave came out of. The constraint now lets those two types carry an earning year alone, and every other type
keeps the full identity requirement, so imported and carried rows stay traceable.
"""
from alembic import op

revision = '0140_leave_use_earning_year'
down_revision = '0139_staff_debt_partial'
branch_labels = None
depends_on = None


def _identity_body() -> str:
    from app.models import _manual_opening_identity_check
    return (
        "((transaction_type IN ('leave_use', 'leave_reversal')) "
        "AND source_operation_key IS NULL AND source_digest IS NULL AND released_on IS NULL "
        "AND (earning_year IS NULL OR earning_year BETWEEN 1 AND 9999)) OR "
        "(source_operation_key IS NULL AND source_digest IS NULL AND earning_year IS NULL AND released_on IS NULL) OR "
        "(source_operation_key IS NOT NULL AND length(trim(source_operation_key)) > 0 "
        "AND source_digest IS NOT NULL AND length(source_digest) = 64 "
        "AND earning_year IS NOT NULL AND earning_year BETWEEN 1 AND 9999 AND released_on IS NOT NULL) OR "
        "COALESCE((" + _manual_opening_identity_check() + "), false)"
    )


def _old_body() -> str:
    from app.models import _manual_opening_identity_check
    return (
        "(source_operation_key IS NULL AND source_digest IS NULL AND earning_year IS NULL AND released_on IS NULL) OR "
        "(source_operation_key IS NOT NULL AND length(trim(source_operation_key)) > 0 "
        "AND source_digest IS NOT NULL AND length(source_digest) = 64 "
        "AND earning_year IS NOT NULL AND earning_year BETWEEN 1 AND 9999 AND released_on IS NOT NULL) OR "
        "COALESCE((" + _manual_opening_identity_check() + "), false)"
    )


def upgrade():
    op.drop_constraint('ck_leave_ledger_source_identity', 'leave_balance_transactions', type_='check')
    op.create_check_constraint('ck_leave_ledger_source_identity', 'leave_balance_transactions', _identity_body())


def downgrade():
    op.drop_constraint('ck_leave_ledger_source_identity', 'leave_balance_transactions', type_='check')
    op.create_check_constraint('ck_leave_ledger_source_identity', 'leave_balance_transactions', _old_body())
