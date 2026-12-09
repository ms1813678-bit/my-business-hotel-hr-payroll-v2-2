"""An entry a debt covers only in part records how much of it the debt holds (review D11).

A debt of 2,500 against entries of 2,000 and 1,000 holds 1,500 of the first and all of the second. Without a place to
put the part, the entry was either marked settled for money the debt did not hold or left looking never deducted, and
the settlement could never finalize even after the debt was paid in full.
"""
import sqlalchemy as sa
from alembic import op

revision = '0139_staff_debt_partial'
down_revision = '0138_staff_settled_by_debt'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('staff_actions', sa.Column('settled_by_debt_amount', sa.Numeric(12, 2), nullable=True))


def downgrade():
    op.drop_column('staff_actions', 'settled_by_debt_amount')
