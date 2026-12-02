"""Persist explicitly confirmed Yiyi delivery appointments; legacy workers stay retired."""
from alembic import op
import sqlalchemy as sa

revision = "0007_yiyi_schedule"
down_revision = "0006_manual_yiyi"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("manual_yiyi_previews", sa.Column("scheduled_at", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("manual_yiyi_previews", "scheduled_at")
