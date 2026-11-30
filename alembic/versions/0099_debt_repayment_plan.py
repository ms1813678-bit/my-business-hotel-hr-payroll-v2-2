"""Repayment plan of a leaver's debt (Mo, relayed by the lead 30 Nov 2026 10:36 text and 10:50 approval of the mockup and list).

How HR decided the employee will repay an open debt: cash at the office, bank transfer, deduction from a later payment, or other
with a note. A plan is not a payment and changes no amount or status. Four nullable columns, no backfill, no ledger effect.
Chain note: down_revision is the n7 head 0098_sync_refused_pushes; the assembler re-chains if the head moved."""
from alembic import op
import sqlalchemy as sa

revision = '0099_debt_repayment_plan'
down_revision = '0098_sync_refused_pushes'
branch_labels = None
depends_on = None

CHECK = "repayment_plan IS NULL OR repayment_plan IN ('cash_office', 'bank_transfer', 'deduct_later', 'other')"


def upgrade():
    op.add_column('employee_debts', sa.Column('repayment_plan', sa.String(20), nullable=True))
    op.add_column('employee_debts', sa.Column('repayment_note', sa.String(200), nullable=True))
    op.add_column('employee_debts', sa.Column('repayment_plan_by', sa.String(80), nullable=True))
    op.add_column('employee_debts', sa.Column('repayment_plan_at', sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint('ck_employee_debts_repayment_plan', 'employee_debts', CHECK)


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM employee_debts WHERE repayment_plan IS NOT NULL')).scalar_one():
        raise RuntimeError('Refusing downgrade: debts carry a recorded repayment plan.')
    op.drop_constraint('ck_employee_debts_repayment_plan', 'employee_debts', type_='check')
    for col in ('repayment_plan_at', 'repayment_plan_by', 'repayment_note', 'repayment_plan'):
        op.drop_column('employee_debts', col)
