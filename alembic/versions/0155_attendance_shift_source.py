"""the scheduled window records where it came from

Lateness was measured against a window the app had inferred from the same punch, so a Reception employee who arrived
at 09:00 matched the 07:00 shift (120 minutes is the matching window) and was charged two hours for arriving at the
hour the match was derived from. The window now says whether a schedule assigned it or the punch suggested it, and
payroll charges lateness only against a scheduled shift (Instinct, 10 Dec 2026).

Revision ID: 0155_attendance_shift_source
Revises: 0154_payroll_carry_in
"""
import sqlalchemy as sa
from alembic import op

revision = '0155_attendance_shift_source'
down_revision = '0154_payroll_carry_in'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('attendance_daily_records') as batch:
        batch.add_column(sa.Column('schedule_source', sa.String(length=24), nullable=True))
        batch.create_check_constraint(
            'ck_attendance_daily_schedule_source',
            "schedule_source IS NULL OR schedule_source IN ('schedule', 'inferred', 'schedule_off_conflict')",
        )


def downgrade():
    with op.batch_alter_table('attendance_daily_records') as batch:
        batch.drop_constraint('ck_attendance_daily_schedule_source', type_='check')
        batch.drop_column('schedule_source')
