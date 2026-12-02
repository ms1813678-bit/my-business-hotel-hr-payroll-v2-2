"""Per-employee Excel-only attendance setting (Mo, 2 Dec 2026, 18:14 and 18:17)."""
from alembic import op
import sqlalchemy as sa

revision = '0119_attendance_excel_only'
down_revision = '0118_lateness_p15_arrival_only'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'attendance_excel_only',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False, unique=True),
        sa.Column('set_by', sa.String(length=80), nullable=False),
        sa.Column('set_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('reason', sa.Text(), nullable=True),
    )


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM attendance_excel_only')).scalar_one():
        raise RuntimeError('Refusing downgrade: Excel-only attendance settings exist.')
    op.drop_table('attendance_excel_only')
