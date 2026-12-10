"""a carried-in deduction names the month it came from, and can be released

The figure on the later item was a bare number. Cancelling the month it came from left the deduction standing on the
later month, still taken, and nothing could tell an applied carry from one that had been released (Main, 10 Dec 2026).
Each carry now names its source item and its target item and keeps a state; a cancelled run releases what it carried.

Revision ID: 0154_payroll_carry_in
Revises: 0153_leave_cash_out_cancelled
"""
import sqlalchemy as sa
from alembic import op

revision = '0154_payroll_carry_in'
down_revision = '0153_leave_cash_out_cancelled'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'payroll_carry_ins',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id'), nullable=False),
        sa.Column('source_item_id', sa.Integer(), sa.ForeignKey('payroll_items.id'), nullable=False),
        sa.Column('target_item_id', sa.Integer(), sa.ForeignKey('payroll_items.id'), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('state', sa.String(length=16), nullable=False, server_default='applied'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_by', sa.String(length=80), nullable=False),
        sa.Column('released_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('released_by', sa.String(length=80), nullable=True),
        sa.Column('release_reason', sa.Text(), nullable=True),
        sa.CheckConstraint('amount > 0', name='ck_payroll_carry_ins_amount'),
        sa.CheckConstraint("state IN ('applied', 'released')", name='ck_payroll_carry_ins_state'),
        sa.UniqueConstraint('target_item_id', name='uq_payroll_carry_ins_target'),
    )


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM payroll_carry_ins')).scalar_one():
        raise RuntimeError('Refusing downgrade: recorded carry-ins exist.')
    op.drop_table('payroll_carry_ins')
