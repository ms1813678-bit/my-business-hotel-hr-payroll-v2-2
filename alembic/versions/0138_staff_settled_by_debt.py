"""An entry whose money moved into a recorded debt says so, and names the debt (review D10).

A leaver's sanction that the pay could not take became part of the debt, but the staff-action ledger kept saying it
was never deducted. `settled_by_debt_at` and `debt_id` record that the debt carries it, so the entry is neither
"never deducted" nor "deducted twice".
"""
import sqlalchemy as sa
from alembic import op

revision = '0138_staff_settled_by_debt'
down_revision = '0137_attendance_excel_only_dates'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('staff_actions', sa.Column('settled_by_debt_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('staff_actions', sa.Column('debt_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_staff_actions_debt_id', 'staff_actions', 'employee_debts', ['debt_id'], ['id'],
                          ondelete='RESTRICT')


def downgrade():
    op.drop_constraint('fk_staff_actions_debt_id', 'staff_actions', type_='foreignkey')
    op.drop_column('staff_actions', 'debt_id')
    op.drop_column('staff_actions', 'settled_by_debt_at')
