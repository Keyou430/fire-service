"""Explicit manual Yiyi confirmation snapshots; no background sending."""
from alembic import op
import sqlalchemy as sa

revision = "0006_manual_yiyi"
down_revision = "0005_publication"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("manual_yiyi_previews",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("organization", sa.String(128), nullable=False, index=True),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("article_id", sa.String(32), sa.ForeignKey("articles.id"), nullable=False),
        sa.Column("published_revision", sa.Integer(), nullable=False),
        sa.Column("publication_version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("member_ids", sa.Text(), nullable=False),
        sa.Column("audience", sa.Text(), nullable=False),
        sa.Column("audience_digest", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False),
        sa.Column("dispatch_id", sa.String(32), sa.ForeignKey("dispatches.id"), nullable=True, unique=True),
        sa.Column("result", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Integer(), nullable=False))


def downgrade():
    op.drop_table("manual_yiyi_previews")
