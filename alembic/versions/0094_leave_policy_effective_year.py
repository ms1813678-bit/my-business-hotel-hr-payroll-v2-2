"""Leave tier policy effective year (writer default design, Mo 28 Nov 18:32:42: tier changes apply from 2027, 2026 as is).

Adds one nullable integer column to leave_policy_versions and to leave_policy_edit_drafts. NULL means the version
carries no effective year (every existing row). A set year must be 2027 or later. No data is changed or recalculated.
Chain note: down_revision must be re-chained by the assembler to the head that exists at assembly time."""
from alembic import op
import sqlalchemy as sa

revision = '0094_leave_policy_effective_year'
down_revision = '0093_payment_methods_four'
branch_labels = None
depends_on = None


def upgrade():
    for table in ('leave_policy_versions', 'leave_policy_edit_drafts'):
        op.add_column(table, sa.Column('effective_from_year', sa.Integer(), nullable=True))
        op.create_check_constraint(f'ck_{table}_effective_year', table,
                                   'effective_from_year IS NULL OR effective_from_year >= 2027')


def downgrade():
    bind = op.get_bind()
    for table in ('leave_policy_versions', 'leave_policy_edit_drafts'):
        if bind.execute(sa.text(f'SELECT count(*) FROM {table} WHERE effective_from_year IS NOT NULL')).scalar_one():
            raise RuntimeError('Refusing downgrade: policy versions with an effective year exist.')
    for table in ('leave_policy_edit_drafts', 'leave_policy_versions'):
        op.drop_constraint(f'ck_{table}_effective_year', table, type_='check')
        op.drop_column(table, 'effective_from_year')
