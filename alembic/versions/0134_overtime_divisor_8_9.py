"""Narrow the daily overtime award divisor to 8 and 9.

The owner's rule (5 Dec 2026, through Main) is 8 hours for everyone and 9 for the maintenance departments, one divisor
on every path. The 12 in the award's CHECK was left over from an earlier rule, and no path writes it: the item column
already allows only 8 and 9, the pay-basis preview refuses 12, and a new award must equal the divisor the item holds.
The constraint now says what the rule says.

The change refuses to run, and says why, if any stored award or receipt still carries a 12. Awards are immutable, so
there is nothing to rewrite, and silently narrowing would either fail on the constraint check or leave a receipt that
can no longer be replayed. Nothing is changed on a database where no such row exists.
"""
import json

from alembic import op

revision = '0134_overtime_divisor_8_9'
down_revision = '0133_release_reopened'
branch_labels = None
depends_on = None

NAME = 'ck_overtime_award_values'
BASE = 'manual_hours >= 0 AND (manual_hours > 0 OR predecessor_id IS NOT NULL)'


def _swap(divisors):
    op.drop_constraint(NAME, 'overtime_day_awards', type_='check')
    op.create_check_constraint(NAME, 'overtime_day_awards', f'{BASE} AND rate_divisor IN ({divisors})')


def upgrade():
    bind = op.get_bind()
    awards = bind.exec_driver_sql(
        'SELECT count(*) FROM overtime_day_awards WHERE rate_divisor NOT IN (8, 9)').scalar()
    receipts = 0
    for (raw,) in bind.exec_driver_sql('SELECT proposal_json FROM overtime_day_review_receipts').fetchall():
        try:
            if json.loads(raw).get('rate_divisor') not in (8, 9):
                receipts += 1
        except (TypeError, ValueError, AttributeError):
            receipts += 1
    if awards or receipts:
        raise RuntimeError(
            f'Refusing to narrow the overtime divisor to 8 and 9: {awards} stored award(s) and {receipts} receipt(s) '
            'carry another divisor. Awards are immutable, so they have to be reviewed by HR, not rewritten here.')
    _swap('8,9')


def downgrade():
    _swap('8,9,12')
