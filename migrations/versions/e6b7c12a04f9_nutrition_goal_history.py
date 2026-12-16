"""Preserve closed nutrition goal versions."""

import sqlalchemy as sa
from alembic import op

revision = "e6b7c12a04f9"
down_revision = "f2a1e7c803bd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nutrition_goal_history",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("calories", sa.Numeric(8, 2), nullable=False),
        sa.Column("protein", sa.Numeric(8, 2), nullable=False),
        sa.Column("fat", sa.Numeric(8, 2), nullable=False),
        sa.Column("carbs", sa.Numeric(8, 2), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "valid_from"),
        sa.CheckConstraint("valid_until > valid_from", name="ck_goal_history_interval"),
        sa.CheckConstraint(
            "calories > 0 AND calories <= 999999.99", name="ck_goal_history_calories"
        ),
        sa.CheckConstraint(
            "protein >= 0 AND protein <= 999999.99", name="ck_goal_history_protein"
        ),
        sa.CheckConstraint("fat >= 0 AND fat <= 999999.99", name="ck_goal_history_fat"),
        sa.CheckConstraint(
            "carbs >= 0 AND carbs <= 999999.99", name="ck_goal_history_carbs"
        ),
    )
    # Existing current goals already carry their latest known version's
    # updated_at. Older overwritten values cannot be reconstructed.


def downgrade() -> None:
    op.execute("""
        DO $migration$
        BEGIN
            IF EXISTS (SELECT 1 FROM nutrition_goal_history) THEN
                RAISE EXCEPTION 'Cannot downgrade while nutrition goal history exists';
            END IF;
        END;
        $migration$
    """)
    op.drop_table("nutrition_goal_history")
