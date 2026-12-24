"""daily_spend: il registro del tetto di spesa, per giorno e per operatore

Revision ID: b3f19a2c7d41
Revises: 4ad76e2628be
Create Date: 2026-12-24 15:30:00

Scritta a mano e confrontata con l'autogenerate: una tabella nuova, nessuna rinomina.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b3f19a2c7d41"
down_revision: str | Sequence[str] | None = "4ad76e2628be"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "daily_spend",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("spent_eur", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("reserved_eur", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.PrimaryKeyConstraint("day", "user_id"),
    )


def downgrade() -> None:
    op.drop_table("daily_spend")
