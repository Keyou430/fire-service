"""Persist hashed employee reader sessions without a separate signing key."""
from alembic import op
import sqlalchemy as sa

revision = "0011_reader_sessions"
down_revision = "0010_cos_image_url"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("employee_reader_sessions",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("origin", sa.String(512), nullable=False),
        sa.Column("subject", sa.String(128), nullable=False),
        sa.Column("organization", sa.String(128), nullable=False),
        sa.Column("unit", sa.String(128), nullable=False),
        sa.Column("employee", sa.String(128), nullable=False),
        sa.Column("issued_at", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False))
    op.create_index("ix_employee_reader_sessions_expires_at", "employee_reader_sessions", ["expires_at"])


def downgrade():
    op.drop_index("ix_employee_reader_sessions_expires_at", table_name="employee_reader_sessions")
    op.drop_table("employee_reader_sessions")
