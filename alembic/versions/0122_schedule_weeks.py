"""Schedule weeks and cells: the second source of the three-source attendance check (U1).

Mo, 4 Dec 2026: shift schedule with leaves, weekly Saturday to Friday. Cells are keyed by DATE. A cell date must lie in
week_start..week_start+6; a CHECK cannot read another table, so two triggers enforce it.
"""
from alembic import op
import sqlalchemy as sa

revision = '0122_schedule_weeks'
down_revision = '0121_payroll_deduction_decisions'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'schedule_weeks',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('department_id', sa.Integer(), sa.ForeignKey('departments.id'), nullable=False),
        sa.Column('week_start', sa.Date(), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='draft'),
        sa.Column('export_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('created_by', sa.String(80), nullable=True),
        sa.UniqueConstraint('department_id', 'week_start', name='uq_schedule_weeks_department_week'),
        sa.CheckConstraint('extract(dow from week_start) = 6', name='ck_schedule_weeks_start_saturday'),
        sa.CheckConstraint("status IN ('draft','returned','approved')", name='ck_schedule_weeks_status'),
    )
    op.create_index('ix_schedule_weeks_department_id', 'schedule_weeks', ['department_id'])
    op.create_table(
        'schedule_cells',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('week_id', sa.Integer(), sa.ForeignKey('schedule_weeks.id', ondelete='CASCADE'), nullable=False),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id'), nullable=False),
        sa.Column('work_date', sa.Date(), nullable=False),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('shift_start', sa.Time(), nullable=True),
        sa.Column('leave_name', sa.Text(), nullable=True),
        sa.UniqueConstraint('week_id', 'employee_id', 'work_date', name='uq_schedule_cells_week_employee_date'),
        sa.CheckConstraint("kind IN ('shift','off','leave')", name='ck_schedule_cells_kind'),
        sa.CheckConstraint(
            "(kind = 'shift' AND shift_start IS NOT NULL AND leave_name IS NULL)"
            " OR (kind = 'leave' AND leave_name IS NOT NULL AND shift_start IS NULL)"
            " OR (kind = 'off' AND shift_start IS NULL AND leave_name IS NULL)",
            name='ck_schedule_cells_kind_fields'),
    )
    op.create_index('ix_schedule_cells_week_id', 'schedule_cells', ['week_id'])
    op.create_index('ix_schedule_cells_employee_id', 'schedule_cells', ['employee_id'])
    op.create_index('ix_schedule_cells_work_date', 'schedule_cells', ['work_date'])
    if op.get_bind().dialect.name == 'postgresql':
        op.execute("""
CREATE FUNCTION schedule_cell_in_week() RETURNS trigger AS $$
DECLARE ws date;
BEGIN
  SELECT week_start INTO ws FROM schedule_weeks WHERE id = NEW.week_id;
  IF NEW.work_date < ws OR NEW.work_date > ws + 6 THEN
    RAISE EXCEPTION 'schedule cell date % is outside the week starting %', NEW.work_date, ws
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql""")
        op.execute("CREATE TRIGGER trg_schedule_cell_in_week BEFORE INSERT OR UPDATE ON schedule_cells "
                   "FOR EACH ROW EXECUTE FUNCTION schedule_cell_in_week()")
        op.execute("""
CREATE FUNCTION schedule_week_keeps_cells() RETURNS trigger AS $$
BEGIN
  IF NEW.week_start <> OLD.week_start AND EXISTS (
      SELECT 1 FROM schedule_cells WHERE week_id = NEW.id
        AND (work_date < NEW.week_start OR work_date > NEW.week_start + 6)) THEN
    RAISE EXCEPTION 'week_start change would leave cells outside the week' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql""")
        op.execute("CREATE TRIGGER trg_schedule_week_keeps_cells BEFORE UPDATE ON schedule_weeks "
                   "FOR EACH ROW EXECUTE FUNCTION schedule_week_keeps_cells()")


def downgrade():
    # A downgrade used to drop both tables whatever they held, so every recorded schedule week and cell went with it and
    # nothing said so (review, 16 Dec 2026). The step back refuses while there is anything to lose.
    bind = op.get_bind()
    weeks = bind.execute(sa.text('SELECT count(*) FROM schedule_weeks')).scalar_one()
    cells = bind.execute(sa.text('SELECT count(*) FROM schedule_cells')).scalar_one()
    if weeks or cells:
        raise RuntimeError(
            f'Refusing downgrade 0122_schedule_weeks: {weeks} schedule week(s) and {cells} schedule cell(s) are '
            'recorded, and this step back drops both tables. Export the schedules first, or restore the backup taken '
            'before this migration.'
        )
    if op.get_bind().dialect.name == 'postgresql':
        op.execute("DROP TRIGGER IF EXISTS trg_schedule_week_keeps_cells ON schedule_weeks")
        op.execute("DROP TRIGGER IF EXISTS trg_schedule_cell_in_week ON schedule_cells")
    op.drop_table('schedule_cells')
    op.drop_table('schedule_weeks')
    if op.get_bind().dialect.name == 'postgresql':
        op.execute("DROP FUNCTION IF EXISTS schedule_week_keeps_cells()")
        op.execute("DROP FUNCTION IF EXISTS schedule_cell_in_week()")
