"""Four payment methods for payroll payouts (item 4). Depends on 0092_employee_debts in this tree (the writer re-chains after 0097).

Mo, 29 Nov 2026 2:07:22 AM "كدا اربع طرق" and 5:25:31 AM "1" (mockup approved): cash, bank transfer, wallet, WeChat for the whole system.
The stored values 'wallet' and 'wechat' are WRITER DEFAULTS. The employee_debt_payments CHECK already has the four values (folded into 0096)."""
from alembic import op
import sqlalchemy as sa

revision = '0093_payment_methods_four'
down_revision = '0092_employee_debts'
branch_labels = None
depends_on = None

NEW = "method IN ('cash', 'bank_transfer', 'wallet', 'wechat')"
OLD = "method IN ('cash', 'bank_transfer')"


def upgrade():
    op.drop_constraint('ck_payroll_payments_method', 'payroll_payments', type_='check')
    op.create_check_constraint('ck_payroll_payments_method', 'payroll_payments', NEW)


def downgrade():
    if op.get_bind().execute(sa.text("SELECT count(*) FROM payroll_payments WHERE method IN ('wallet', 'wechat')")).scalar_one():
        raise RuntimeError('Refusing downgrade: payroll payments with wallet or WeChat exist.')
    op.drop_constraint('ck_payroll_payments_method', 'payroll_payments', type_='check')
    op.create_check_constraint('ck_payroll_payments_method', 'payroll_payments', OLD)
