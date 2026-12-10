"""let a recorded debt payment be reversed

A payment recorded by mistake closed the month for good: the reopen refuses a debt that carries a payment, and nothing
deleted or reversed the payment, so the debt read as settled and the employee may never have paid (Main, 10 Dec 2026).
The payment now carries its own reversal, with a reason and an audit row; nothing is deleted.

Revision ID: 0151_debt_payment_reversal
Revises: 0150_payroll_run_cancelled
"""
import sqlalchemy as sa
from alembic import op

revision = '0151_debt_payment_reversal'
down_revision = '0150_payroll_run_cancelled'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('employee_debt_payments', sa.Column('reversed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('employee_debt_payments', sa.Column('reversed_by', sa.String(length=80), nullable=True))
    op.add_column('employee_debt_payments', sa.Column('reversal_reason', sa.String(length=300), nullable=True))


def downgrade():
    op.drop_column('employee_debt_payments', 'reversal_reason')
    op.drop_column('employee_debt_payments', 'reversed_by')
    op.drop_column('employee_debt_payments', 'reversed_at')
