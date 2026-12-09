"""Every export number a week was issued stays resolvable after a re-export (SCH-3 a).

`schedule_weeks.export_id` holds one number per week, so re-exporting the same department and week overwrote the
earlier number. A workbook printed before the re-export then named a week through a number nothing carried any more,
and the valid returned file was refused as `foreign_workbook` (or, worse, the store step compared it against the
week's newer number and refused it there).

This adds `schedule_export_issues`: one row per number issued for a week. A returned file resolves through it, so
every file the screen ever printed still names its week. `schedule_weeks.export_id` stays as the last number issued,
for display, and keeps its unique constraint from 0135.
"""
import sqlalchemy as sa
from alembic import op

revision = '0136_schedule_export_issues'
down_revision = '0135_schedule_export_number'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    op.create_table(
        'schedule_export_issues',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('week_id', sa.Integer(), sa.ForeignKey('schedule_weeks.id', ondelete='CASCADE'), nullable=False),
        sa.Column('export_id', sa.Integer(), nullable=False),
        sa.Column('issued_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('week_id', 'export_id', name='uq_schedule_export_issues_week_export'),
    )
    op.create_index('ix_schedule_export_issues_export_id', 'schedule_export_issues', ['export_id'])
    # The register's current number for each week was issued at some point, so seed it: without this, a file printed
    # before this migration would stop resolving.
    bind.exec_driver_sql(
        'INSERT INTO schedule_export_issues (week_id, export_id, issued_at) '
        'SELECT id, export_id, coalesce(created_at, now()) FROM schedule_weeks WHERE export_id IS NOT NULL')


def downgrade():
    op.drop_index('ix_schedule_export_issues_export_id', table_name='schedule_export_issues')
    op.drop_table('schedule_export_issues')
