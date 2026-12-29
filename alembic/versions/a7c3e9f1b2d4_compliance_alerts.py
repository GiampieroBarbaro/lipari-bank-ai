"""compliance_alerts

Revision ID: a7c3e9f1b2d4
Revises: f6b2d8e4a1c9
Create Date: 2026-12-29 13:40:00

Scritta come l'avrebbe scritta --autogenerate, e controllata con alembic check: una tabella
sola, le altre non si toccano. Il vincolo unique su idempotency_key è la garanzia che la stessa
segnalazione non nasca due volte, anche con due chiamate nello stesso istante.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a7c3e9f1b2d4"
down_revision: str | Sequence[str] | None = "f6b2d8e4a1c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "compliance_alerts",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("account_id", sa.String(length=34), nullable=False),
        sa.Column("opened_by", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index(
        op.f("ix_compliance_alerts_account_id"), "compliance_alerts", ["account_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_compliance_alerts_account_id"), table_name="compliance_alerts")
    op.drop_table("compliance_alerts")
