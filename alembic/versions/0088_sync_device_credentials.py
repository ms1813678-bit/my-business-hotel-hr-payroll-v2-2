"""Sync device credential (stage 3, writer default). Depends on 0087_sync_pairing_slots. Adds two nullable columns."""
from alembic import op
import sqlalchemy as sa

revision = '0088_sync_device_credentials'
down_revision = '0087_sync_pairing_slots'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('sync_device_states', sa.Column('credential_hash', sa.String(64), nullable=True))
    op.add_column('sync_device_states', sa.Column('credential_issued_at', sa.DateTime(timezone=True), nullable=True))


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM sync_device_states WHERE credential_hash IS NOT NULL')).scalar_one():
        raise RuntimeError('Refusing downgrade: device credentials exist.')
    op.drop_column('sync_device_states', 'credential_issued_at')
    op.drop_column('sync_device_states', 'credential_hash')
