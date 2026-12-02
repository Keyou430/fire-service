"""Publication scheduling; legacy delivery history retained."""
from alembic import op
import sqlalchemy as sa

revision = "0005_publication"
down_revision = "0004_operations"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("articles", sa.Column("publication_version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("articles", sa.Column("scheduled_at", sa.Integer(), nullable=True))
    op.add_column("articles", sa.Column("scheduled_revision", sa.Integer(), nullable=True))
    op.add_column("articles", sa.Column("publication_reason", sa.String(128), nullable=False, server_default=""))
    op.create_table("publication_jobs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("organization", sa.String(128), nullable=False),
        sa.Column("article_id", sa.String(32), sa.ForeignKey("articles.id"), nullable=False),
        sa.Column("article_revision", sa.Integer(), nullable=False),
        sa.Column("publication_version", sa.Integer(), nullable=False),
        sa.Column("scheduled_at", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(128), nullable=False, server_default=""),
        sa.Column("created_at", sa.Integer(), nullable=False),
        sa.Column("finished_at", sa.Integer(), nullable=True),
        sa.UniqueConstraint("article_id", "publication_version"))
    op.create_index("ix_publication_jobs_organization", "publication_jobs", ["organization"])
    op.create_index("ix_publication_jobs_status", "publication_jobs", ["status", "scheduled_at"])
    op.execute("UPDATE dispatches SET status='blocked', reason='content_delivery_retired' WHERE status IN ('queued','scheduled')")
    op.execute("UPDATE dispatches SET status='unknown', reason='content_delivery_retired' WHERE status='sending'")
    op.execute("UPDATE delivery_attempts SET status='unknown' WHERE status='sending'")


def downgrade():
    raise RuntimeError("不支持破坏性降级；保留内容与历史并按隔离恢复流程操作")
