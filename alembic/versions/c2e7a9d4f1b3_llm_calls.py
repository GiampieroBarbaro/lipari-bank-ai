"""llm_calls, il registro dei costi

Revision ID: c2e7a9d4f1b3
Revises: b9d4f2a6c8e1
Create Date: 2026-12-30 13:40:00

Scritta come l'avrebbe scritta --autogenerate: una create_table e quattro indici, niente altro.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c2e7a9d4f1b3"
down_revision: str | Sequence[str] | None = "b9d4f2a6c8e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "llm_calls",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("endpoint", sa.String(length=32), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column("cost_eur", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("run_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_llm_calls_created_at"), "llm_calls", ["created_at"], unique=False)
    op.create_index(op.f("ix_llm_calls_endpoint"), "llm_calls", ["endpoint"], unique=False)
    op.create_index(op.f("ix_llm_calls_run_id"), "llm_calls", ["run_id"], unique=False)
    op.create_index(op.f("ix_llm_calls_username"), "llm_calls", ["username"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_llm_calls_username"), table_name="llm_calls")
    op.drop_index(op.f("ix_llm_calls_run_id"), table_name="llm_calls")
    op.drop_index(op.f("ix_llm_calls_endpoint"), table_name="llm_calls")
    op.drop_index(op.f("ix_llm_calls_created_at"), table_name="llm_calls")
    op.drop_table("llm_calls")
