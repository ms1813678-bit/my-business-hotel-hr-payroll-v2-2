"""Refunded absence days: one row per employee and day paid back by a refund by date, unique so no day is refunded twice."""
from alembic import op
import sqlalchemy as sa

revision = '0115_refunded_absence_days'
down_revision = '0114_absence_day_weights'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('refunded_absence_days',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('work_date', sa.Date(), nullable=False),
        sa.Column('staff_action_id', sa.Integer(), sa.ForeignKey('staff_actions.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('employee_id', 'work_date', name='uq_refunded_absence_day'))
    op.create_index('ix_refunded_absence_days_employee_id', 'refunded_absence_days', ['employee_id'])
    op.create_index('ix_refunded_absence_days_staff_action_id', 'refunded_absence_days', ['staff_action_id'])


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM refunded_absence_days')).scalar_one():
        raise RuntimeError('Refusing downgrade: refunded absence days exist.')
    op.drop_table('refunded_absence_days')
