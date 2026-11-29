"""Leave tier effective year may be 2026 (Mo, WhatsApp 30 Nov 2026 12:08:51 AM "2026 كمان", reply to the 12:08:31 question).

Relaxes the check from effective_from_year >= 2027 to >= 2026 on leave_policy_versions and leave_policy_edit_drafts.
No data is changed or recalculated. Chain note: down_revision must be re-chained by the assembler to the head at assembly time."""
from alembic import op

revision = '0096_leave_policy_year_2026'
down_revision = '0095_job_applications'
branch_labels = None
depends_on = None

TABLES = ('leave_policy_versions', 'leave_policy_edit_drafts')


def upgrade():
    for table in TABLES:
        op.drop_constraint(f'ck_{table}_effective_year', table, type_='check')
        op.create_check_constraint(f'ck_{table}_effective_year', table,
                                   'effective_from_year IS NULL OR effective_from_year >= 2026')


def downgrade():
    bind = op.get_bind()
    from sqlalchemy import text
    for table in TABLES:
        if bind.execute(text(f'SELECT count(*) FROM {table} WHERE effective_from_year = 2026')).scalar_one():
            raise RuntimeError('Refusing downgrade: policy versions effective in 2026 exist.')
    for table in TABLES:
        op.drop_constraint(f'ck_{table}_effective_year', table, type_='check')
        op.create_check_constraint(f'ck_{table}_effective_year', table,
                                   'effective_from_year IS NULL OR effective_from_year >= 2027')
