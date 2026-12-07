"""Store the overtime divisor each payroll item was priced with.

Mo's decision, 5 Dec 2026 through Main (8 hours, 9 for the departments HR names), and the rule
payroll_workflow._employee_snapshot_on_date already states: payroll must not silently use a later-effective
department for an earlier month. The close used to read the live department for the divisor, so a transfer
in the middle of a month priced the whole month by today's department while the payslip printed the
department on the 1st, and a recompute through the AI reopen path moved the money silently. The divisor is
now stored on the item, taken from the department on the 1st, and recompute, reopen and the screens read it.

Items created before this migration stay null: they keep reading the live department, which is what they
were priced with, so no closed month changes its money.
"""
from alembic import op
import sqlalchemy as sa

revision = '0125_item_overtime_divisor'
down_revision = '0124_overtime_divisor_depts'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('payroll_items', sa.Column('overtime_divisor_hours', sa.Integer(), nullable=True))
    op.create_check_constraint(
        'ck_payroll_items_overtime_divisor',
        'payroll_items',
        'overtime_divisor_hours IS NULL OR overtime_divisor_hours IN (8, 9)',
    )


def downgrade():
    op.drop_constraint('ck_payroll_items_overtime_divisor', 'payroll_items', type_='check')
    op.drop_column('payroll_items', 'overtime_divisor_hours')
