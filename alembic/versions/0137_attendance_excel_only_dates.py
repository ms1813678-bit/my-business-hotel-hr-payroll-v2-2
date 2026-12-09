"""The Excel-only flag carries the day it took effect and the day it was cleared (ATT-1).

A month used to read today's flag, so clearing it rewrote how earlier months priced and setting it removed lateness
money from months that were already closed. Both dates make the flag readable per month, and a cleared flag keeps its
row instead of deleting the history.

`effective_from` is backfilled from `set_at`, the day the flag was actually set, so every row that exists now keeps
the meaning it had.
"""
import sqlalchemy as sa
from alembic import op

revision = '0137_attendance_excel_only_dates'
down_revision = '0136_schedule_export_issues'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('attendance_excel_only', sa.Column('effective_from', sa.Date(), nullable=True))
    op.add_column('attendance_excel_only', sa.Column('cleared_on', sa.Date(), nullable=True))
    op.get_bind().exec_driver_sql(
        'UPDATE attendance_excel_only SET effective_from = CAST(set_at AS date) WHERE effective_from IS NULL')


def downgrade():
    op.drop_column('attendance_excel_only', 'cleared_on')
    op.drop_column('attendance_excel_only', 'effective_from')
