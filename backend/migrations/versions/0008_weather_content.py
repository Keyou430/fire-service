"""Structured weather/news links and backward-compatible API Key credentials."""
from alembic import op
import sqlalchemy as sa

revision = "0008_weather_content"
down_revision = "0007_yiyi_schedule"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("weather_credentials", sa.Column("auth_type", sa.String(16), nullable=False, server_default="jwt"))
    op.create_table("weather_article_links",
        sa.Column("article_id", sa.String(32), sa.ForeignKey("articles.id"), primary_key=True),
        sa.Column("organization", sa.String(128), nullable=False, index=True),
        sa.Column("alert_id", sa.String(32), sa.ForeignKey("weather_alerts.id"), nullable=False),
        sa.Column("alert_revision", sa.Integer(), nullable=False),
        sa.Column("source_digest", sa.String(64), nullable=False),
        sa.Column("location_revision", sa.Integer(), nullable=False),
        sa.Column("settings_revision", sa.Integer(), nullable=False),
        sa.Column("credentials_revision", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.Integer(), nullable=False),
        sa.UniqueConstraint("organization", "alert_id", "alert_revision"))
    op.create_table("article_notice_links",
        sa.Column("article_id", sa.String(32), sa.ForeignKey("articles.id"), primary_key=True),
        sa.Column("notice_id", sa.String(32), sa.ForeignKey("articles.id"), primary_key=True))


def downgrade():
    op.drop_table("article_notice_links")
    op.drop_table("weather_article_links")
    op.drop_column("weather_credentials", "auth_type")
