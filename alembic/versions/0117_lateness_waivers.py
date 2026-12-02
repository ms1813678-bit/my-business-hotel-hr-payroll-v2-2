"""HR cancels a lateness or early-leave deduction for one day or a whole month (Mo, 2 Dec 2026, 18:39)."""
from alembic import op
import sqlalchemy as sa

revision = '0117_lateness_waivers'
down_revision = '0116_lateness_p15_early'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'lateness_waivers',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('scope', sa.String(length=10), nullable=False),
        sa.Column('work_date', sa.Date(), nullable=True),
        sa.Column('month_start', sa.Date(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('waived_by', sa.String(length=80), nullable=False),
        sa.Column('waived_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("scope IN ('day', 'month')", name='ck_lateness_waiver_scope'),
        sa.CheckConstraint("(scope = 'day' AND work_date IS NOT NULL) OR (scope = 'month' AND work_date IS NULL)",
                           name='ck_lateness_waiver_shape'),
        sa.CheckConstraint("length(trim(reason)) > 0", name='ck_lateness_waiver_reason'),
    )
    op.create_index('ix_lateness_waivers_employee_id', 'lateness_waivers', ['employee_id'])
    op.create_index('uq_lateness_waiver_day', 'lateness_waivers', ['employee_id', 'work_date'], unique=True,
                    postgresql_where=sa.text("scope = 'day'"), sqlite_where=sa.text("scope = 'day'"))
    op.create_index('uq_lateness_waiver_month', 'lateness_waivers', ['employee_id', 'month_start'], unique=True,
                    postgresql_where=sa.text("scope = 'month'"), sqlite_where=sa.text("scope = 'month'"))


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM lateness_waivers')).scalar_one():
        raise RuntimeError('Refusing downgrade: lateness waivers exist.')
    op.drop_index('uq_lateness_waiver_month', table_name='lateness_waivers')
    op.drop_index('uq_lateness_waiver_day', table_name='lateness_waivers')
    op.drop_index('ix_lateness_waivers_employee_id', table_name='lateness_waivers')
    op.drop_table('lateness_waivers')
