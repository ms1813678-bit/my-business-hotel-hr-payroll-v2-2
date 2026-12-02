"""P15 also covers an early leave (Mo, 2 Dec 2026, 17:36): drop the arrival-only check."""
from alembic import op
import sqlalchemy as sa

revision = '0116_lateness_p15_early'
down_revision = '0115_refunded_absence_days'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('lateness_permissions') as batch:
        batch.drop_constraint('ck_lateness_permission_p15_arrival', type_='check')


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT count(*) FROM lateness_permissions WHERE code = 'P15' AND kind <> 'late'")).scalar_one():
        raise RuntimeError('Refusing downgrade: P15 early-leave permissions exist.')
    with op.batch_alter_table('lateness_permissions') as batch:
        batch.create_check_constraint('ck_lateness_permission_p15_arrival', "code <> 'P15' OR kind = 'late'")
