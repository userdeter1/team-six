"""Crée les tables documents, document_chunks (pgvector + tsvector) et experience_extraite (BE-07).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MAX_DOCUMENT_SIZE_BYTES = 10 * 1024 * 1024
EMBEDDING_DIMENSION = 1536


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("candidature_id", sa.BigInteger(), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("nom_fichier", sa.Text(), nullable=False),
        sa.Column("chemin_stockage", sa.String(length=255), nullable=False),
        sa.Column("mime", sa.String(length=128), nullable=False),
        sa.Column("taille_octets", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("texte_extrait", sa.Text(), nullable=True),
        sa.Column("indexe_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "type IN ('cv', 'lettre', 'diplome', 'certificat', 'autre')",
            name="ck_documents_type",
        ),
        sa.CheckConstraint(
            "mime IN ("
            "'application/pdf', "
            "'application/vnd.openxmlformats-officedocument.wordprocessingml.document', "
            "'image/png', "
            "'image/jpeg'"
            ")",
            name="ck_documents_mime",
        ),
        sa.CheckConstraint(
            f"taille_octets > 0 AND taille_octets <= {MAX_DOCUMENT_SIZE_BYTES}",
            name="ck_documents_taille_octets_range",
        ),
        sa.CheckConstraint("char_length(sha256) = 64", name="ck_documents_sha256_len"),
        sa.ForeignKeyConstraint(
            ["candidature_id"],
            ["candidatures.id"],
            name="fk_documents_candidature_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chemin_stockage", name="uq_documents_chemin_stockage"),
    )
    op.create_index("ix_documents_candidature_id", "documents", ["candidature_id"])
    op.create_index("ix_documents_type", "documents", ["type"])
    op.create_index("ix_documents_sha256", "documents", ["sha256"])
    op.create_index("ix_documents_candidature_type", "documents", ["candidature_id", "type"])

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("offre_id", sa.BigInteger(), nullable=False),
        sa.Column("candidature_id", sa.BigInteger(), nullable=False),
        sa.Column("canal_source", sa.String(length=32), nullable=False),
        sa.Column("section", sa.String(length=64), nullable=False),
        sa.Column(
            "chunk_index",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("page_start", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column("contenu", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIMENSION), nullable=False),
        sa.Column("tsv", postgresql.TSVECTOR(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name="fk_document_chunks_document_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidature_id"],
            ["candidatures.id"],
            name="fk_document_chunks_candidature_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_document_chunks_document_id", "document_chunks", ["document_id"])
    op.create_index("ix_document_chunks_offre_id", "document_chunks", ["offre_id"])
    op.create_index("ix_document_chunks_candidature_id", "document_chunks", ["candidature_id"])
    op.create_index(
        "ix_document_chunks_offre_candidature",
        "document_chunks",
        ["offre_id", "candidature_id"],
    )
    op.create_index("ix_document_chunks_canal_source", "document_chunks", ["canal_source"])
    op.create_index("ix_document_chunks_section", "document_chunks", ["section"])
    op.create_index(
        "ix_document_chunks_tsv",
        "document_chunks",
        ["tsv"],
        postgresql_using="gin",
    )
    op.create_index(
        "ix_document_chunks_embedding_hnsw",
        "document_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.create_table(
        "experience_extraite",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("document_id", sa.BigInteger(), nullable=True),
        sa.Column("candidature_id", sa.BigInteger(), nullable=False),
        sa.Column("chunk_id", sa.BigInteger(), nullable=True),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("organisation", sa.Text(), nullable=True),
        sa.Column("poste", sa.Text(), nullable=True),
        sa.Column("secteur", sa.Text(), nullable=True),
        sa.Column(
            "outils",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("debut", sa.Date(), nullable=True),
        sa.Column("fin", sa.Date(), nullable=True),
        sa.Column("duree_mois", sa.SmallInteger(), nullable=True),
        sa.Column(
            "en_cours",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("extrait_source", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "type IN ('experience_pro', 'formation', 'projet', 'stage')",
            name="ck_experience_extraite_type",
        ),
        sa.CheckConstraint(
            "duree_mois IS NULL OR duree_mois >= 0",
            name="ck_experience_extraite_duree_mois_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name="fk_experience_extraite_document_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidature_id"],
            ["candidatures.id"],
            name="fk_experience_extraite_candidature_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["document_chunks.id"],
            name="fk_experience_extraite_chunk_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_experience_extraite_document_id", "experience_extraite", ["document_id"])
    op.create_index(
        "ix_experience_extraite_candidature_id",
        "experience_extraite",
        ["candidature_id"],
    )
    op.create_index("ix_experience_extraite_chunk_id", "experience_extraite", ["chunk_id"])
    op.create_index("ix_experience_extraite_type", "experience_extraite", ["type"])
    op.create_index("ix_experience_extraite_secteur", "experience_extraite", ["secteur"])
    op.create_index(
        "ix_experience_extraite_outils",
        "experience_extraite",
        ["outils"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_experience_extraite_outils", table_name="experience_extraite")
    op.drop_index("ix_experience_extraite_secteur", table_name="experience_extraite")
    op.drop_index("ix_experience_extraite_type", table_name="experience_extraite")
    op.drop_index("ix_experience_extraite_chunk_id", table_name="experience_extraite")
    op.drop_index("ix_experience_extraite_candidature_id", table_name="experience_extraite")
    op.drop_index("ix_experience_extraite_document_id", table_name="experience_extraite")
    op.drop_table("experience_extraite")

    op.drop_index("ix_document_chunks_embedding_hnsw", table_name="document_chunks")
    op.drop_index("ix_document_chunks_tsv", table_name="document_chunks")
    op.drop_index("ix_document_chunks_section", table_name="document_chunks")
    op.drop_index("ix_document_chunks_canal_source", table_name="document_chunks")
    op.drop_index("ix_document_chunks_offre_candidature", table_name="document_chunks")
    op.drop_index("ix_document_chunks_candidature_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_offre_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_document_id", table_name="document_chunks")
    op.drop_table("document_chunks")

    op.drop_index("ix_documents_candidature_type", table_name="documents")
    op.drop_index("ix_documents_sha256", table_name="documents")
    op.drop_index("ix_documents_type", table_name="documents")
    op.drop_index("ix_documents_candidature_id", table_name="documents")
    op.drop_table("documents")
