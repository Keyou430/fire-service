"""Fixed weather monitoring location and source lifecycle metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0002_weather_location"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("weather_locations",
        sa.Column("organization", sa.String(128), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("accuracy", sa.Float(), nullable=True),
        sa.Column("located_at", sa.Integer(), nullable=True),
        sa.Column("confirmed_by", sa.String(128), nullable=False),
        sa.Column("confirmed_at", sa.Integer(), nullable=False),
        sa.Column("poll_after", sa.Integer(), nullable=False),
        sa.Column("last_attempt_at", sa.Integer(), nullable=True),
        sa.Column("observation", sa.Text(), nullable=True),
        sa.Column("observation_error", sa.String(64), nullable=False),
        sa.Column("alerts_checked_at", sa.Integer(), nullable=True),
        sa.Column("alerts_error", sa.String(64), nullable=False))
    op.add_column("weather_alerts", sa.Column("location_revision", sa.Integer(), nullable=True))
    op.add_column("weather_alerts", sa.Column("source_digest", sa.String(64), nullable=False, server_default=""))
    op.add_column("weather_alerts", sa.Column("attributions", sa.Text(), nullable=False, server_default="[]"))


def downgrade():
    # Application rollback keeps monitoring, alert and approval history intact.
    raise RuntimeError("不支持破坏性降级；回滚应用请保留数据库历史，并按备份恢复流程操作")
