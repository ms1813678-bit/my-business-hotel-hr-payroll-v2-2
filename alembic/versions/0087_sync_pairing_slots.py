"""Sync pairing slots (item 6). Depends on 0086_sync_executor_state. Adds one table only."""
from alembic import op
import sqlalchemy as sa

revision = '0087_sync_pairing_slots'
down_revision = '0086_sync_executor_state'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('sync_pairing_slots',
        sa.Column('slot', sa.String(64), primary_key=True),
        sa.Column('intended_role', sa.String(20), nullable=False),
        sa.Column('record_json', sa.Text(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.CheckConstraint('version >= 1', name='ck_sync_pairing_slots_version'),
        sa.CheckConstraint("intended_role IN ('system_admin', 'finance', 'assistant_manager')",
                           name='ck_sync_pairing_slots_role'))


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM sync_pairing_slots')).scalar_one():
        raise RuntimeError('Refusing downgrade: pairing slots exist.')
    op.drop_table('sync_pairing_slots')
