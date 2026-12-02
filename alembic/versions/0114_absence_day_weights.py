"""Absence day weight: a recorded absence day (U) can be raised from 1 to 2 deduction days by HR.

Only weight-2 rows are stored; a day without a row weighs 1.
"""
from alembic import op
import sqlalchemy as sa

revision = '0114_absence_day_weights'
down_revision = '0113_lateness_permissions'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('absence_day_weights',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('work_date', sa.Date(), nullable=False),
        sa.Column('weight', sa.Integer(), nullable=False),
        sa.Column('set_by', sa.String(80), nullable=False),
        sa.Column('set_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('reason', sa.Text()),
        sa.UniqueConstraint('employee_id', 'work_date', name='uq_absence_day_weight_day'),
        sa.CheckConstraint('weight = 2', name='ck_absence_day_weight_value'))
    op.create_index('ix_absence_day_weights_employee_id', 'absence_day_weights', ['employee_id'])
    op.create_index('ix_absence_day_weights_work_date', 'absence_day_weights', ['work_date'])


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM absence_day_weights')).scalar_one():
        raise RuntimeError('Refusing downgrade: absence day weights exist.')
    op.drop_table('absence_day_weights')
