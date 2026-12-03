"""Record HR's approve/cancel decision on each deduction line of a payroll item.

Mo chose the per-line control on 4 Dec 2026 (mockup 1): an approve and a cancel on every deduction line HR
can already change. The decision, its reason, the user and the time live on the item and in the audit log; a
cancelled line keeps its amount for the record and leaves the deduction total and the net.
"""
from alembic import op
import sqlalchemy as sa

revision = '0121_payroll_deduction_decisions'
down_revision = '0120_payroll_lateness_manual'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('payroll_items', sa.Column('deduction_decisions', sa.Text(), nullable=True))


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM payroll_items WHERE deduction_decisions IS NOT NULL')).scalar_one():
        raise RuntimeError('Refusing downgrade: payroll items carry recorded deduction decisions.')
    op.drop_column('payroll_items', 'deduction_decisions')
