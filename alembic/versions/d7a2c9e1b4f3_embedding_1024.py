"""embedding a 1024 dimensioni

Revision ID: d7a2c9e1b4f3
Revises: c5d1e8a4f2b7
Create Date: 2026-12-28 14:00:00

Un vettore da 1536 non si converte in uno da 1024: lo spazio è un altro. I passaggi esistenti si
cancellano, e si reingeriscono con il modello nuovo (scripts/ingest_docs.py).
"""

from collections.abc import Sequence

import pgvector.sqlalchemy

from alembic import op

revision: str = "d7a2c9e1b4f3"
down_revision: str | Sequence[str] | None = "c5d1e8a4f2b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _cambia(dim: int) -> None:
    op.drop_index("ix_document_chunks_embedding", table_name="document_chunks")
    op.execute("DELETE FROM document_chunks")  # vettori di un altro spazio: non servono più
    op.alter_column(
        "document_chunks",
        "embedding",
        type_=pgvector.sqlalchemy.vector.VECTOR(dim=dim),
        existing_nullable=False,
        postgresql_using=f"embedding::vector({dim})",
    )
    op.create_index(
        "ix_document_chunks_embedding",
        "document_chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def upgrade() -> None:
    _cambia(1024)


def downgrade() -> None:
    _cambia(1536)

