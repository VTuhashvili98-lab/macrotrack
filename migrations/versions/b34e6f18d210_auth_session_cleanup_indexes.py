"""Index terminal auth sessions for scheduled cleanup.

Revision ID: b34e6f18d210
Revises: a32f9d04c8b1
"""

from alembic import op

revision = "b34e6f18d210"
down_revision = "a32f9d04c8b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])
    op.create_index("ix_auth_sessions_revoked_at", "auth_sessions", ["revoked_at"])


def downgrade() -> None:
    op.drop_index("ix_auth_sessions_revoked_at", table_name="auth_sessions")
    op.drop_index("ix_auth_sessions_expires_at", table_name="auth_sessions")
