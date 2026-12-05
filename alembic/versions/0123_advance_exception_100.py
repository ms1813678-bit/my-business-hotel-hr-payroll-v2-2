"""Move the stored default of the exception ceiling to 100% of basic.

Mo's decision, 5 Dec 2026, through Main: the exception ceiling is 100% of the cap basis (it was 50%). The
code ceiling, the policy screen and the default policy move with this. Requests already stored keep the
rates recorded when they were made, so only the column default changes here.
"""
from alembic import op
import sqlalchemy as sa

revision = '0123_advance_exception_100'
down_revision = '0122_schedule_weeks'
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column('advance_requests', 'exceptional_percent_snapshot',
                    existing_type=sa.Numeric(5, 2), existing_nullable=False,
                    server_default='100')


def downgrade():
    op.alter_column('advance_requests', 'exceptional_percent_snapshot',
                    existing_type=sa.Numeric(5, 2), existing_nullable=False,
                    server_default='50')
