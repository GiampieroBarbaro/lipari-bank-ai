"""ricerca per parole: tsvector calcolato e indice GIN su document_chunks

Revision ID: e3f4a1c8d2b6
Revises: d7a2c9e1b4f3
Create Date: 2026-12-28 14:30:00

Una colonna generata (GENERATED ALWAYS ... STORED): Postgres la riempie anche per i passaggi che
ci sono già, e la tiene allineata a content a ogni scrittura. Niente da reingerire.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e3f4a1c8d2b6"
down_revision: str | Sequence[str] | None = "d7a2c9e1b4f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "document_chunks",
        sa.Column(
            "ricerca",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('simple', content)", persisted=True),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_document_chunks_ricerca",
        "document_chunks",
        ["ricerca"],
        unique=False,
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_document_chunks_ricerca", table_name="document_chunks")
    op.drop_column("document_chunks", "ricerca")
