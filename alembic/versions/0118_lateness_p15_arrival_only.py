"""P15 is for a late arrival only (Mo, 2 Dec 2026, 19:12): bring back the arrival-only check dropped by 0116."""
from alembic import op
import sqlalchemy as sa

revision = '0118_lateness_p15_arrival_only'
down_revision = '0117_lateness_waivers'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT count(*) FROM lateness_permissions WHERE code = 'P15' AND kind <> 'late'")).scalar_one():
        raise RuntimeError('Refusing upgrade: P15 early-leave permissions exist. Move them to P120 first.')
    with op.batch_alter_table('lateness_permissions') as batch:
        batch.create_check_constraint('ck_lateness_permission_p15_arrival', "code <> 'P15' OR kind = 'late'")


def downgrade():
    with op.batch_alter_table('lateness_permissions') as batch:
        batch.drop_constraint('ck_lateness_permission_p15_arrival', type_='check')
