"""Mark a payroll item whose lateness deduction HR typed.

The lateness rules run only when the run is created, so a permission or a waiver added afterwards left a
stale figure in the draft. The rules are now re-run on refresh, and this flag keeps a typed figure out of
that re-run (it is the reviewer's own number by design).
"""
from alembic import op
import sqlalchemy as sa

revision = '0120_payroll_lateness_manual'
down_revision = '0119_attendance_excel_only'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'payroll_items',
        sa.Column('lateness_manual', sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM payroll_items WHERE lateness_manual')).scalar_one():
        raise RuntimeError('Refusing downgrade: payroll items carry a typed lateness figure.')
    op.drop_column('payroll_items', 'lateness_manual')
