"""Leaver debt (item 4, letter z, step 2). Adds employee_debts and employee_debt_payments.

Rule (Mo, 29 Nov 2026, 12:35:02 quoted reply; the relayed confirmation is from the parent agent): all unpaid advance parts are deducted from the
final dues; a shortfall is a debt and the settlement stays open until it is paid. Table shape, payment methods and no write-off are WRITER DEFAULTS."""
from alembic import op
import sqlalchemy as sa

revision = '0092_employee_debts'
down_revision = '0091_advance_cap_exception'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'employee_debts',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('payroll_item_id', sa.Integer(), sa.ForeignKey('payroll_items.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('status', sa.String(10), nullable=False, server_default='open'),
        sa.Column('created_by', sa.String(80), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('payroll_item_id', name='uq_employee_debts_payroll_item_id'),
        sa.CheckConstraint('amount > 0', name='ck_employee_debts_amount'),
        sa.CheckConstraint("status IN ('open', 'paid')", name='ck_employee_debts_status'),
    )
    op.create_index('ix_employee_debts_employee_id', 'employee_debts', ['employee_id'])
    op.create_table(
        'employee_debt_payments',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('debt_id', sa.Integer(), sa.ForeignKey('employee_debts.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('method', sa.String(20), nullable=False),
        sa.Column('reference', sa.String(200), nullable=True),
        sa.Column('recorded_by', sa.String(80), nullable=False),
        sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('amount > 0', name='ck_employee_debt_payments_amount'),
        sa.CheckConstraint("method IN ('cash', 'bank_transfer', 'wallet', 'wechat')", name='ck_employee_debt_payments_method'),
    )
    op.create_index('ix_employee_debt_payments_debt_id', 'employee_debt_payments', ['debt_id'])


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM employee_debts')).scalar_one():
        raise RuntimeError('Refusing downgrade: employee debts are recorded.')
    op.drop_index('ix_employee_debt_payments_debt_id', table_name='employee_debt_payments')
    op.drop_table('employee_debt_payments')
    op.drop_index('ix_employee_debts_employee_id', table_name='employee_debts')
    op.drop_table('employee_debts')
