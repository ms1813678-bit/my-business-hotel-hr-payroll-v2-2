"""Separate employee-month payroll allowances. No backfill or default awards."""
from alembic import op
import sqlalchemy as sa

revision = '0102_payroll_allowances'
down_revision = '0101_advance_window_exception'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('payroll_item_allowances',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('payroll_item_id', sa.Integer(), sa.ForeignKey('payroll_items.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('kind', sa.String(30), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('note', sa.String(200), nullable=False, server_default=''),
        sa.Column('created_by', sa.String(80), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('updated_by', sa.String(80), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.UniqueConstraint('payroll_item_id', 'kind', name='uq_payroll_allowance_kind'),
        sa.CheckConstraint("kind IN ('housing','transport','meal','communication','job_nature','supervisory','cost_of_living','shift','uniform','other')", name='ck_payroll_allowance_kind'),
        sa.CheckConstraint('amount >= 0 AND amount <= 9999999999.99', name='ck_payroll_allowance_amount'),
        sa.CheckConstraint("kind <> 'other' OR length(trim(note)) > 0", name='ck_payroll_allowance_other_note'))
    op.create_index('ix_payroll_item_allowances_payroll_item_id', 'payroll_item_allowances', ['payroll_item_id'])
    op.execute("""CREATE FUNCTION guard_payroll_allowance_write() RETURNS trigger AS $$
    DECLARE parent integer; state text;
    BEGIN
        IF TG_OP = 'UPDATE' AND NEW.payroll_item_id <> OLD.payroll_item_id THEN
            RAISE EXCEPTION 'allowance parent cannot change';
        END IF;
        IF TG_OP = 'DELETE' THEN parent := OLD.payroll_item_id; ELSE parent := NEW.payroll_item_id; END IF;
        SELECT r.status INTO state FROM payroll_runs r JOIN payroll_items i ON i.payroll_run_id=r.id
            WHERE i.id=parent FOR UPDATE OF r, i;
        IF state IS NULL OR state NOT IN ('draft','reopened') OR EXISTS
            (SELECT 1 FROM payroll_payments WHERE payroll_item_id=parent) THEN
            RAISE EXCEPTION 'allowances require an editable unpaid payroll item';
        END IF;
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END; $$ LANGUAGE plpgsql""")
    op.execute('CREATE TRIGGER trg_payroll_allowance_write BEFORE INSERT OR UPDATE OR DELETE ON payroll_item_allowances '
               'FOR EACH ROW EXECUTE FUNCTION guard_payroll_allowance_write()')


def downgrade():
    if op.get_bind().execute(sa.text('SELECT EXISTS (SELECT 1 FROM payroll_item_allowances)')).scalar_one():
        raise RuntimeError('Refusing downgrade: payroll allowances exist.')
    op.drop_table('payroll_item_allowances')
    op.execute('DROP FUNCTION guard_payroll_allowance_write()')
