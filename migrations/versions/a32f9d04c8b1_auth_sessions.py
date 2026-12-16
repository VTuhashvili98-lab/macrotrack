"""Add refresh token families and absolute session expiry.

Revision ID: a32f9d04c8b1
Revises: e6b7c12a04f9
"""

import sqlalchemy as sa
from alembic import op

revision = "a32f9d04c8b1"
down_revision = "e6b7c12a04f9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "user_id"),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.add_column("refresh_tokens", sa.Column("session_id", sa.Integer()))
    # Legacy rotations have no lineage. Preserve hashes but invalidate every
    # old token rather than invent a family and permit undetectable replay.
    op.execute(
        """INSERT INTO auth_sessions (id, user_id, created_at, expires_at, revoked_at)
        SELECT id, user_id, created_at, expires_at, CURRENT_TIMESTAMP
        FROM refresh_tokens"""
    )
    op.execute(
        """UPDATE refresh_tokens SET session_id = id,
        revoked_at = COALESCE(revoked_at, CURRENT_TIMESTAMP)"""
    )
    op.execute(
        """SELECT setval(pg_get_serial_sequence('auth_sessions', 'id'),
        COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM auth_sessions"""
    )
    op.alter_column("refresh_tokens", "session_id", nullable=False)
    op.create_index("ix_refresh_tokens_session_id", "refresh_tokens", ["session_id"])
    op.create_foreign_key(
        "fk_refresh_tokens_auth_session",
        "refresh_tokens",
        "auth_sessions",
        ["session_id", "user_id"],
        ["id", "user_id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    # The old implementation cannot enforce family revocation or absolute expiry.
    # Invalidate any tokens issued under the newer policy before removing it.
    op.execute(
        "UPDATE refresh_tokens SET revoked_at = COALESCE(revoked_at, CURRENT_TIMESTAMP)"
    )
    op.drop_constraint(
        "fk_refresh_tokens_auth_session", "refresh_tokens", type_="foreignkey"
    )
    op.drop_index("ix_refresh_tokens_session_id", table_name="refresh_tokens")
    op.drop_column("refresh_tokens", "session_id")
    op.drop_index("ix_auth_sessions_user_id", table_name="auth_sessions")
    op.drop_table("auth_sessions")
