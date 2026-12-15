"""A leave entry moved to the open month says which month it was about.

Additive: no row is rewritten. The column is the one advances and staff actions already carry.
"""
import sqlalchemy as sa
from alembic import op

revision = '0156_leave_retroactive_month'
down_revision = '0155_attendance_shift_source'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('leave_records', sa.Column('retroactive_for_month', sa.Date(), nullable=True))


def downgrade():
    op.drop_column('leave_records', 'retroactive_for_month')
