"""Future-only advance percentages; integration must wire the predecessor."""
from alembic import op
import sqlalchemy as sa

revision = '0106_advance_policy'
down_revision = '0105_PLACEHOLDER_REPLACE_AT_INTEGRATION'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('advance_policy_changes',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('ordinary_percent', sa.Numeric(5,2), nullable=False),
        sa.Column('exceptional_percent', sa.Numeric(5,2), nullable=False),
        sa.Column('previous_ordinary', sa.Numeric(5,2), nullable=False),
        sa.Column('previous_exceptional', sa.Numeric(5,2), nullable=False),
        sa.Column('changed_by', sa.String(80), nullable=False),
        sa.Column('changed_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('reason', sa.String(500), nullable=False),
        sa.CheckConstraint('ordinary_percent > 0 AND ordinary_percent <= exceptional_percent AND exceptional_percent <= 100', name='ck_advance_policy_percent'),
        sa.CheckConstraint('length(trim(reason)) > 0', name='ck_advance_policy_reason'))
    op.add_column('advance_requests',sa.Column('ordinary_percent_snapshot',sa.Numeric(5,2),nullable=False,server_default='25'))
    op.add_column('advance_requests',sa.Column('exceptional_percent_snapshot',sa.Numeric(5,2),nullable=False,server_default='50'))
    op.create_check_constraint('ck_advance_request_policy_percent','advance_requests',
        'ordinary_percent_snapshot > 0 AND ordinary_percent_snapshot <= exceptional_percent_snapshot AND exceptional_percent_snapshot <= 100')
    op.execute("""CREATE FUNCTION prevent_advance_policy_mutation() RETURNS trigger AS $$
    BEGIN RAISE EXCEPTION 'advance policy history is append-only'; END; $$ LANGUAGE plpgsql""")
    op.execute('CREATE TRIGGER trg_advance_policy_mutation BEFORE UPDATE OR DELETE ON advance_policy_changes FOR EACH ROW EXECUTE FUNCTION prevent_advance_policy_mutation()')
    op.execute('CREATE TRIGGER trg_advance_policy_truncate BEFORE TRUNCATE ON advance_policy_changes FOR EACH STATEMENT EXECUTE FUNCTION prevent_advance_policy_mutation()')
    op.execute("""CREATE FUNCTION guard_advance_policy_snapshot() RETURNS trigger AS $$
    BEGIN
        IF NEW.ordinary_percent_snapshot IS DISTINCT FROM OLD.ordinary_percent_snapshot
           OR NEW.exceptional_percent_snapshot IS DISTINCT FROM OLD.exceptional_percent_snapshot THEN
            RAISE EXCEPTION 'advance percentage snapshots are immutable';
        END IF;
        RETURN NEW;
    END; $$ LANGUAGE plpgsql""")
    op.execute('CREATE TRIGGER trg_advance_policy_snapshot BEFORE UPDATE ON advance_requests FOR EACH ROW EXECUTE FUNCTION guard_advance_policy_snapshot()')


def downgrade():
    bind=op.get_bind()
    if bind.execute(sa.text('SELECT EXISTS(SELECT 1 FROM advance_policy_changes) OR EXISTS(SELECT 1 FROM advance_requests WHERE ordinary_percent_snapshot <> 25 OR exceptional_percent_snapshot <> 50)')).scalar_one():
        raise RuntimeError('Refusing downgrade: changed advance policies or snapshots exist.')
    op.execute('DROP TRIGGER trg_advance_policy_snapshot ON advance_requests')
    op.execute('DROP FUNCTION guard_advance_policy_snapshot()')
    op.drop_constraint('ck_advance_request_policy_percent','advance_requests',type_='check')
    op.drop_column('advance_requests','exceptional_percent_snapshot')
    op.drop_column('advance_requests','ordinary_percent_snapshot')
    op.drop_table('advance_policy_changes')
    op.execute('DROP FUNCTION prevent_advance_policy_mutation()')
