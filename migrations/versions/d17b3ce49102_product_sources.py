"""Track external catalog identifiers separately from product identity."""

import sqlalchemy as sa
from alembic import op

revision = "d17b3ce49102"
down_revision = "c47d5b26af31"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "product_sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("external_id", sa.String(64), nullable=False),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "source", "external_id", name="uq_product_sources_external"
        ),
    )
    op.create_index("ix_product_sources_product_id", "product_sources", ["product_id"])


def downgrade() -> None:
    op.drop_table("product_sources")
