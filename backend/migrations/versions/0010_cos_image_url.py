"""Keep the permanent COS location alongside the immutable local attachment."""
from alembic import op
import sqlalchemy as sa

revision = "0010_cos_image_url"
down_revision = "0009_yiyi_publications"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("media", sa.Column("perm_url", sa.String(2048), nullable=True))
    op.create_index("ix_media_perm_url", "media", ["perm_url"])


def downgrade():
    op.drop_index("ix_media_perm_url", table_name="media")
    op.drop_column("media", "perm_url")
