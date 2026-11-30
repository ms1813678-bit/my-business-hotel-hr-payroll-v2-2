"""Payroll register marks: HR-to-finance ready notice and finance approval/disbursed mark."""
from alembic import op
import sqlalchemy as sa

revision = '0107_payroll_register_marks'
down_revision = '0106_advance_policy'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('payroll_runs', sa.Column('finance_ready_by', sa.String(80)))
    op.add_column('payroll_runs', sa.Column('finance_ready_at', sa.DateTime(timezone=True)))
    op.add_column('payroll_runs', sa.Column('register_approved_by', sa.String(80)))
    op.add_column('payroll_runs', sa.Column('register_approved_at', sa.DateTime(timezone=True)))


def downgrade():
    for name in ('register_approved_at', 'register_approved_by', 'finance_ready_at', 'finance_ready_by'):
        op.drop_column('payroll_runs', name)
