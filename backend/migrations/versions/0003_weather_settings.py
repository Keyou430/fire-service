"""Weather runtime settings and credential references managed by administrators."""
from alembic import op
import sqlalchemy as sa

revision = "0003_weather_settings"
down_revision = "0002_weather_location"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("weather_settings",
        sa.Column("organization", sa.String(128), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("poll_seconds", sa.Integer(), nullable=False),
        sa.Column("fresh_seconds", sa.Integer(), nullable=False),
        sa.Column("event_codes", sa.Text(), nullable=False),
        sa.Column("updated_by", sa.String(128), nullable=False),
        sa.Column("updated_at", sa.Integer(), nullable=False))
    op.create_table("weather_credentials",
        sa.Column("organization", sa.String(128), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("api_host", sa.String(253), nullable=False),
        sa.Column("credential_id", sa.String(128), nullable=False),
        sa.Column("developer_id", sa.String(128), nullable=False),
        sa.Column("project_id", sa.String(128), nullable=False),
        sa.Column("key_storage_key", sa.String(36), nullable=False),
        sa.Column("key_updated_at", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(128), nullable=False),
        sa.Column("updated_at", sa.Integer(), nullable=False))


def downgrade():
    raise RuntimeError("不支持破坏性降级；回滚应用保留配置与密钥引用，并按备份恢复流程操作")
