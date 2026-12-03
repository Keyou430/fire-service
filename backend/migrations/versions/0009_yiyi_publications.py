"""Durable automatic upstream publication mappings and interruption recovery."""
from alembic import op
import sqlalchemy as sa

revision = "0009_yiyi_publications"
down_revision = "0008_weather_content"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("yiyi_publications",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("organization", sa.String(128), nullable=False),
        sa.Column("article_id", sa.String(32), sa.ForeignKey("articles.id"), nullable=False),
        sa.Column("origin", sa.String(512), nullable=False),
        sa.Column("published_revision", sa.Integer(), nullable=False),
        sa.Column("publication_version", sa.Integer(), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("content_id", sa.String(128), nullable=True),
        sa.Column("draft_revision", sa.Integer(), nullable=True),
        sa.Column("article_revision", sa.Integer(), nullable=True),
        sa.Column("prior_article_revision", sa.Integer(), nullable=True),
        sa.Column("phase", sa.String(32), nullable=False),
        sa.Column("owner", sa.String(32), nullable=False),
        sa.Column("lease_until", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("error_code", sa.String(128), nullable=False),
        sa.Column("updated_at", sa.Integer(), nullable=False),
        sa.UniqueConstraint("organization", "article_id", "origin"),
        sa.UniqueConstraint("organization", "origin", "content_id"))


def downgrade():
    op.drop_table("yiyi_publications")
