"""One export number, one week: the register's counter and the unique constraint (SCH-1).

The export number was `max(export_id) + 1` read with no lock, so two exports opened at the same moment took the same
number. The returned file then resolved through an unordered `.first()`, which meant a valid returned week could be
refused as another week's, and the same file could resolve to a different row between runs.

This adds the counter row the number is handed out from under SELECT ... FOR UPDATE, seeds it from the register's
current maximum so no number is reissued, and adds the unique constraint on schedule_weeks.export_id.

It refuses to run, and says which numbers, if the register already carries a duplicated export number: two weeks that
already share a number have to be looked at by HR, and picking one of them here would silently change which week a
returned file belongs to.
"""
import sqlalchemy as sa
from alembic import op

revision = '0135_schedule_export_number'
down_revision = '0134_overtime_divisor_8_9'
branch_labels = None
depends_on = None

COUNTER_ID = 1
UNIQUE = 'uq_schedule_weeks_export_id'


def upgrade():
    bind = op.get_bind()
    duplicates = bind.exec_driver_sql(
        'SELECT export_id, count(*) AS weeks FROM schedule_weeks WHERE export_id IS NOT NULL '
        'GROUP BY export_id HAVING count(*) > 1 ORDER BY export_id').fetchall()
    if duplicates:
        shown = ', '.join(f'{export_id} on {weeks} weeks' for export_id, weeks in duplicates)
        raise RuntimeError(
            f'Refusing to make the schedule export number unique: {len(duplicates)} number(s) already name more than '
            f'one week ({shown}). A returned file for those numbers cannot be resolved to one week, so they have to be '
            'reviewed, not picked between here.')
    op.create_table(
        'schedule_export_counters',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('last_export_id', sa.Integer(), nullable=False, server_default='0'),
    )
    highest = bind.exec_driver_sql('SELECT coalesce(max(export_id), 0) FROM schedule_weeks').scalar() or 0
    bind.exec_driver_sql('INSERT INTO schedule_export_counters (id, last_export_id) VALUES (%s, %s)',
                         (COUNTER_ID, int(highest)))
    op.create_unique_constraint(UNIQUE, 'schedule_weeks', ['export_id'])


def downgrade():
    op.drop_constraint(UNIQUE, 'schedule_weeks', type_='unique')
    op.drop_table('schedule_export_counters')
