"""2026 leave tier recalculation: immutable review batch, its items and per-employee HR manager decisions.

Mo's answer 2 to question 9 (30 Nov 2026, relayed by Main): recompute the recorded 2026 months that contain a tier change day,
show the differences, and let the HR manager approve before anything is applied. Nothing here changes a balance: an approved
item is applied only through the existing reversal + replacement month correction (app/leave_month_correction.py).

Chain note: down_revision is the current local head 0100_insurance_entries. The integrator renumbers this file and sets
down_revision to the real head when 0101 (item 4) and 0102 (allowances) are in place."""
from alembic import op
import sqlalchemy as sa

revision = '0105_leave_tier_recalc_batches'
down_revision = '0104_drop_job_applications'
branch_labels = None
depends_on = None

TABLES = ('leave_recalc_batches', 'leave_recalc_items', 'leave_recalc_decisions')


def upgrade():
    op.create_table('leave_recalc_batches',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('year', sa.Integer(), nullable=False),
        sa.Column('source_digest', sa.String(64), nullable=False),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('admin_accounts.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.CheckConstraint('year BETWEEN 2000 AND 2100', name='ck_leave_recalc_batch_year'))
    op.create_table('leave_recalc_items',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('batch_id', sa.String(64), sa.ForeignKey('leave_recalc_batches.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('month_start', sa.Date(), nullable=False),
        sa.Column('state', sa.String(12), nullable=False),
        sa.Column('old_amount', sa.String(64)),
        sa.Column('new_amount', sa.String(64)),
        sa.Column('delta', sa.String(64)),
        sa.Column('switch_day', sa.Integer()),
        sa.Column('tier_from', sa.Integer()),
        sa.Column('tier_to', sa.Integer()),
        sa.Column('blocked_reason', sa.String(40)),
        sa.Column('item_digest', sa.String(64), nullable=False),
        sa.UniqueConstraint('batch_id', 'employee_id', 'month_start', name='uq_leave_recalc_item'),
        sa.CheckConstraint("state IN ('actionable','blocked')", name='ck_leave_recalc_item_state'),
        sa.CheckConstraint("(state = 'actionable' AND old_amount IS NOT NULL AND new_amount IS NOT NULL AND delta IS NOT NULL "
                           "AND blocked_reason IS NULL) OR (state = 'blocked' AND blocked_reason IS NOT NULL)",
                           name='ck_leave_recalc_item_shape'),
        sa.CheckConstraint('EXTRACT(DAY FROM month_start) = 1', name='ck_leave_recalc_item_month'))
    op.create_index('ix_leave_recalc_items_batch', 'leave_recalc_items', ['batch_id', 'employee_id'])
    op.create_table('leave_recalc_decisions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('item_id', sa.Integer(), sa.ForeignKey('leave_recalc_items.id', ondelete='RESTRICT'), nullable=False, unique=True),
        sa.Column('decision', sa.String(10), nullable=False),
        sa.Column('outcome', sa.String(10), nullable=False),
        sa.Column('decided_by', sa.Integer(), sa.ForeignKey('admin_accounts.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('operation_id', sa.String(64)),
        sa.Column('result_digest', sa.String(64)),
        sa.Column('error_code', sa.String(40)),
        sa.CheckConstraint("decision IN ('accepted','rejected')", name='ck_leave_recalc_decision'),
        sa.CheckConstraint("outcome IN ('applied','stale','none')", name='ck_leave_recalc_outcome'),
        sa.CheckConstraint("btrim(reason) <> ''", name='ck_leave_recalc_reason'),
        sa.CheckConstraint("(decision = 'rejected' AND outcome = 'none' AND operation_id IS NULL) OR "
                           "(decision = 'accepted' AND outcome = 'applied' AND operation_id IS NOT NULL AND result_digest IS NOT NULL) OR "
                           "(decision = 'accepted' AND outcome = 'stale' AND error_code IS NOT NULL)",
                           name='ck_leave_recalc_decision_shape'))
    op.execute("""CREATE FUNCTION prevent_leave_recalc_mutation() RETURNS trigger AS $$
    BEGIN RAISE EXCEPTION 'leave recalculation batch evidence is immutable'; END; $$ LANGUAGE plpgsql""")
    for table in TABLES:
        op.execute(f'CREATE TRIGGER trg_{table}_row BEFORE UPDATE OR DELETE ON {table} '
                   'FOR EACH ROW EXECUTE FUNCTION prevent_leave_recalc_mutation()')
        op.execute(f'CREATE TRIGGER trg_{table}_truncate BEFORE TRUNCATE ON {table} '
                   'FOR EACH STATEMENT EXECUTE FUNCTION prevent_leave_recalc_mutation()')


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM leave_recalc_batches')).scalar_one():
        raise RuntimeError('Refusing downgrade: leave recalculation review evidence exists.')
    for table in reversed(TABLES):
        op.drop_table(table)
    op.execute('DROP FUNCTION prevent_leave_recalc_mutation()')
