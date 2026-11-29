"""Insurance-years counter: the date HR entered an employee's whole insurance years (Mo, WhatsApp 30 Nov 2026 12:43:22 AM and 12:45:45 AM).

The entered whole years plus the completed years since this date make the live insurance years, so the 30-day tier starts on the exact
day the counter reaches 10. NULL keeps the earlier per-month rule. No data is changed. Chain note: down_revision must be re-chained by
the assembler to the head at assembly time."""
from alembic import op
import sqlalchemy as sa

revision = '0097_insurance_entered_on'
down_revision = '0096_leave_policy_year_2026'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('employees', sa.Column('insurance_years_entered_on', sa.Date(), nullable=True))


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM employees WHERE insurance_years_entered_on IS NOT NULL')).scalar_one():
        raise RuntimeError('Refusing downgrade: employees carry an insurance-years entry date.')
    op.drop_column('employees', 'insurance_years_entered_on')
