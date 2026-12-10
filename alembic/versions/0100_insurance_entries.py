"""Append-only insurance-years entry history with per-month resolution (owner decision, 30 Nov 2026).

HR enters whole insurance years, the date entered and the birth date. A correction applies from the first month with no
earning receipt; posted months keep the values they were posted with (owner choice option 1 twice: typed years
count from day 1 of that open month). Each entry is a snapshot; the employees columns stay as a mirror of the latest entry.
The table is main-only (no sync_uid, never replicated). Existing employees with any of the three values get one 'baseline'
row copied exactly (no effective month), so the source reads entries only for them and every old digest stays the same.

Chain note: down_revision is the clearance head 0099_debt_repayment_plan."""
from alembic import op
import sqlalchemy as sa

revision = '0100_insurance_entries'
down_revision = '0099_debt_repayment_plan'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('employee_insurance_entries',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('whole_years', sa.Numeric(8, 4)),
        sa.Column('entered_on', sa.Date()),
        sa.Column('birth_date', sa.Date()),
        sa.Column('effective_month', sa.Date()),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('recorded_by', sa.Integer(), sa.ForeignKey('admin_accounts.id', ondelete='RESTRICT')),
        sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.CheckConstraint("kind IN ('baseline','entry')", name='ck_insurance_entry_kind'),
        sa.CheckConstraint('whole_years IS NULL OR whole_years >= 0', name='ck_insurance_entry_years_nonnegative'),
        sa.CheckConstraint("(kind = 'baseline' AND effective_month IS NULL) OR "
                           "(kind = 'entry' AND effective_month IS NOT NULL AND EXTRACT(DAY FROM effective_month) = 1)",
                           name='ck_insurance_entry_effective_month'),
        sa.CheckConstraint("kind = 'baseline' OR ((whole_years IS NULL) = (entered_on IS NULL) AND "
                           "(whole_years IS NULL OR whole_years = trunc(whole_years)))",
                           name='ck_insurance_entry_pair_and_whole'),
        sa.CheckConstraint("kind = 'baseline' OR btrim(reason) <> ''", name='ck_insurance_entry_reason'))
    op.create_index('ix_insurance_entries_employee', 'employee_insurance_entries', ['employee_id', 'effective_month', 'id'])
    op.create_index('uq_insurance_entry_one_baseline', 'employee_insurance_entries', ['employee_id'], unique=True,
                    postgresql_where=sa.text("kind = 'baseline'"))
    op.execute("""INSERT INTO employee_insurance_entries(employee_id, kind, whole_years, entered_on, birth_date, effective_month, reason)
        SELECT id, 'baseline', prior_insurance_years, insurance_years_entered_on, birth_date, NULL,
               'قيم سابقة منسوخة عند إنشاء سجل الإدخالات'
        FROM employees
        WHERE prior_insurance_years IS NOT NULL OR insurance_years_entered_on IS NOT NULL OR birth_date IS NOT NULL""")
    op.execute("""CREATE FUNCTION prevent_insurance_entry_mutation() RETURNS trigger AS $$
    BEGIN RAISE EXCEPTION 'insurance entry history is append-only'; END; $$ LANGUAGE plpgsql""")
    op.execute('CREATE TRIGGER trg_insurance_entry_row_mutation BEFORE UPDATE OR DELETE ON employee_insurance_entries '
               'FOR EACH ROW EXECUTE FUNCTION prevent_insurance_entry_mutation()')
    op.execute('CREATE TRIGGER trg_insurance_entry_truncate BEFORE TRUNCATE ON employee_insurance_entries '
               'FOR EACH STATEMENT EXECUTE FUNCTION prevent_insurance_entry_mutation()')
    op.execute("""CREATE FUNCTION check_insurance_entry_insert() RETURNS trigger AS $$
    BEGIN
        IF NEW.kind = 'baseline' AND EXISTS (SELECT 1 FROM employee_insurance_entries WHERE employee_id = NEW.employee_id) THEN
            RAISE EXCEPTION 'a baseline must be the first insurance row of an employee';
        END IF;
        IF NEW.kind = 'entry' AND EXISTS (SELECT 1 FROM employee_insurance_entries
                WHERE employee_id = NEW.employee_id AND kind = 'entry' AND effective_month > NEW.effective_month) THEN
            RAISE EXCEPTION 'an insurance entry cannot take effect before an earlier entry';
        END IF;
        RETURN NEW;
    END; $$ LANGUAGE plpgsql""")
    op.execute('CREATE TRIGGER trg_insurance_entry_insert BEFORE INSERT ON employee_insurance_entries '
               'FOR EACH ROW EXECUTE FUNCTION check_insurance_entry_insert()')
    # Instinct-only commit invariant: an employee that HAS an HR entry carries the latest entry in its mirror columns. Both
    # sides are checked at commit. A secondary device has an empty entries table, so it still accepts normal mirror pulls.
    op.execute("""CREATE FUNCTION check_insurance_mirror(emp integer) RETURNS void AS $$
    DECLARE latest employee_insurance_entries%ROWTYPE; mirror employees%ROWTYPE;
    BEGIN
        -- Only an employee with an HR entry (written on the main laptop only) is guarded. A baseline alone is just a copy,
        -- so a secondary device keeps accepting normal mirror pulls for employees it holds a baseline for.
        IF NOT EXISTS (SELECT 1 FROM employee_insurance_entries WHERE employee_id = emp AND kind = 'entry') THEN RETURN; END IF;
        SELECT * INTO latest FROM employee_insurance_entries WHERE employee_id = emp
            ORDER BY (kind = 'entry') DESC, effective_month DESC NULLS LAST, id DESC LIMIT 1;
        IF NOT FOUND THEN RETURN; END IF;
        SELECT * INTO mirror FROM employees WHERE id = emp;
        IF NOT FOUND THEN RETURN; END IF;
        IF mirror.prior_insurance_years IS DISTINCT FROM latest.whole_years
           OR mirror.insurance_years_entered_on IS DISTINCT FROM latest.entered_on
           OR mirror.birth_date IS DISTINCT FROM latest.birth_date THEN
            RAISE EXCEPTION 'employee insurance columns must equal the latest insurance entry';
        END IF;
    END; $$ LANGUAGE plpgsql""")
    op.execute("""CREATE FUNCTION check_insurance_mirror_from_entry() RETURNS trigger AS $$
    BEGIN PERFORM check_insurance_mirror(NEW.employee_id); RETURN NULL; END; $$ LANGUAGE plpgsql""")
    op.execute("""CREATE FUNCTION check_insurance_mirror_from_employee() RETURNS trigger AS $$
    BEGIN PERFORM check_insurance_mirror(NEW.id); RETURN NULL; END; $$ LANGUAGE plpgsql""")
    op.execute('CREATE CONSTRAINT TRIGGER trg_insurance_mirror_from_entry AFTER INSERT ON employee_insurance_entries '
               'DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_insurance_mirror_from_entry()')
    op.execute('CREATE CONSTRAINT TRIGGER trg_insurance_mirror_from_employee AFTER UPDATE OF prior_insurance_years, '
               'insurance_years_entered_on, birth_date ON employees '
               'DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_insurance_mirror_from_employee()')


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT count(*) FROM employee_insurance_entries WHERE kind = 'entry'")).scalar_one():
        raise RuntimeError('Refusing downgrade: HR insurance entries exist.')
    op.execute('DROP TRIGGER trg_insurance_mirror_from_employee ON employees')
    op.execute('DROP TRIGGER trg_insurance_mirror_from_entry ON employee_insurance_entries')
    op.execute('DROP TRIGGER trg_insurance_entry_insert ON employee_insurance_entries')
    op.execute('DROP TRIGGER trg_insurance_entry_truncate ON employee_insurance_entries')
    op.execute('DROP TRIGGER trg_insurance_entry_row_mutation ON employee_insurance_entries')
    for name in ('check_insurance_mirror_from_employee()', 'check_insurance_mirror_from_entry()', 'check_insurance_mirror(integer)',
                 'check_insurance_entry_insert()', 'prevent_insurance_entry_mutation()'):
        op.execute(f'DROP FUNCTION {name}')
    # Baselines only: the employees columns already hold their values, nothing is lost.
    op.drop_table('employee_insurance_entries')
