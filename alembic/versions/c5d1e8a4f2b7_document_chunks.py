"""document chunks

Revision ID: c5d1e8a4f2b7
Revises: 4ad76e2628be
Create Date: 2026-12-28 13:40:00

Generata con --autogenerate e completata con le due righe del Blueprint: l'import di
pgvector.sqlalchemy e CREATE EXTENSION prima della colonna Vector.
"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # l'autogenerate lo usa e non lo importa
import sqlalchemy as sa

from alembic import op

revision: str = "c5d1e8a4f2b7"
down_revision: str | Sequence[str] | None = "4ad76e2628be"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")  # prima di ogni colonna Vector
    op.create_table(
        "document_chunks",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("document_id", sa.String(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.vector.VECTOR(dim=1536), nullable=False),
        sa.Column("chunk_metadata", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_document_chunks_document_id"), "document_chunks", ["document_id"], unique=False
    )
    op.create_index(
        "ix_document_chunks_embedding",
        "document_chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    """Downgrade schema. L'estensione resta: altre tabelle potrebbero usarla."""
    op.drop_index(
        "ix_document_chunks_embedding",
        table_name="document_chunks",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.drop_index(op.f("ix_document_chunks_document_id"), table_name="document_chunks")
    op.drop_table("document_chunks")
