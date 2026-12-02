"""Durable administrator notification delivery and maintenance evidence."""
from alembic import op
import sqlalchemy as sa

revision = "0004_operations"
down_revision = "0003_weather_settings"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("admin_notifications", sa.Column("send_started_at", sa.Integer(), nullable=True))
    op.add_column("admin_notifications", sa.Column("submitted_at", sa.Integer(), nullable=True))
    op.add_column("worker_state", sa.Column("last_result", sa.Text(), nullable=False, server_default="{}"))
    op.create_table("notification_attempts",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("notification_id", sa.String(32), sa.ForeignKey("admin_notifications.id"), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("recipient_count", sa.Integer(), nullable=False),
        sa.Column("recipients_version", sa.String(128), nullable=False),
        sa.Column("provider_message_id", sa.String(200), nullable=True),
        sa.Column("started_at", sa.Integer(), nullable=False),
        sa.Column("finished_at", sa.Integer(), nullable=True),
        sa.UniqueConstraint("notification_id", "attempt_no"))
    op.create_index("ix_news_cursors_expires_at", "news_cursors", ["expires_at"])
    op.create_index("ix_admin_notifications_status", "admin_notifications", ["status", "created_at"])


def downgrade():
    raise RuntimeError("不支持破坏性降级；保留投递历史并按备份恢复流程操作")
