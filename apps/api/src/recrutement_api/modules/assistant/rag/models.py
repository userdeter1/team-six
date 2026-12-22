"""Modèles SQLModel du pipeline RAG (`document_chunks` et `experience_extraite`)."""

from datetime import UTC, date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR
from sqlalchemy.orm import registry as sa_registry
from sqlmodel import Field, SQLModel

EMBEDDING_DIMENSION = 1536

EXPERIENCE_TYPES: tuple[str, ...] = (
    "experience_pro",
    "formation",
    "projet",
    "stage",
)

# Registre SQLAlchemy isolé de `SQLModel.metadata` : les tables canoniques `document_chunks`
# et `experience_extraite` sont gérées et migrées par `modules/documents` (BE-07 / 0008),
# évitant toute collision lors d'`import_models()` tout en préservant l'isolation modulaire.
_RAG_REGISTRY = sa_registry()


class _RagSQLModel(SQLModel, registry=_RAG_REGISTRY):
    """Base SQLModel isolée pour les accès ORM du pipeline RAG."""


def _utcnow() -> datetime:
    return datetime.now(UTC)


class DocumentChunk(_RagSQLModel, table=True):
    """Passage de document indexé pour la recherche hybride (vecteurs + plein texte français).

    Les colonnes `offre_id`, `candidature_id` et `canal_source` sont dénormalisées afin que le
    filtrage RBAC/ABAC soit toujours appliqué en SQL *avant* la recherche vectorielle.
    """

    __tablename__ = "document_chunks"
    __table_args__ = (
        Index("ix_document_chunks_offre_candidature", "offre_id", "candidature_id"),
        Index("ix_document_chunks_tsv", "tsv", postgresql_using="gin"),
        Index(
            "ix_document_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    document_id: int = Field(
        sa_column=Column(BigInteger, nullable=False, index=True),
    )
    offre_id: int = Field(
        sa_column=Column(BigInteger, nullable=False, index=True),
    )
    candidature_id: int = Field(
        sa_column=Column(BigInteger, nullable=False, index=True),
    )
    canal_source: str = Field(
        sa_column=Column(String(32), nullable=False, index=True),
    )
    section: str = Field(
        sa_column=Column(String(64), nullable=False, index=True),
    )
    chunk_index: int = Field(
        default=0,
        sa_column=Column(Integer, nullable=False, server_default=text("0")),
    )
    page_start: int | None = Field(
        default=None,
        sa_column=Column(Integer, nullable=True),
    )
    page_end: int | None = Field(
        default=None,
        sa_column=Column(Integer, nullable=True),
    )
    contenu: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    embedding: Any = Field(
        sa_column=Column(Vector(EMBEDDING_DIMENSION), nullable=False),
    )
    tsv: Any = Field(
        default=None,
        sa_column=Column(TSVECTOR, nullable=False),
    )
    created_at: datetime = Field(
        default_factory=_utcnow,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("now()"),
        ),
    )


class ExperienceExtraite(_RagSQLModel, table=True):
    """Expérience, formation, projet ou stage extrait à l'import du CV.

    Permet au RAG et à la présélection de distinguer formellement une expérience professionnelle
    réelle d'une formation courte (ex. « formation Power BI de 2 jours »). `duree_mois` est toujours
    calculée en code Python, jamais confiée au LLM.
    """

    __tablename__ = "experience_extraite"
    __table_args__ = (
        CheckConstraint(
            "type IN ('experience_pro', 'formation', 'projet', 'stage')",
            name="ck_experience_extraite_type",
        ),
        CheckConstraint(
            "duree_mois IS NULL OR duree_mois >= 0",
            name="ck_experience_extraite_duree_mois_non_negative",
        ),
        Index("ix_experience_extraite_outils", "outils", postgresql_using="gin"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    document_id: int = Field(
        sa_column=Column(BigInteger, nullable=False, index=True),
    )
    candidature_id: int = Field(
        sa_column=Column(BigInteger, nullable=False, index=True),
    )
    chunk_id: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("document_chunks.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),
    )
    type: str = Field(
        sa_column=Column(String(32), nullable=False, index=True),
    )
    organisation: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    poste: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    secteur: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True, index=True),
    )
    outils: list[str] = Field(
        default_factory=list,
        sa_column=Column(
            ARRAY(Text),
            nullable=False,
            server_default=text("'{}'::text[]"),
        ),
    )
    debut: date | None = Field(
        default=None,
        sa_column=Column(Date, nullable=True),
    )
    fin: date | None = Field(
        default=None,
        sa_column=Column(Date, nullable=True),
    )
    duree_mois: int | None = Field(
        default=None,
        sa_column=Column(SmallInteger, nullable=True),
    )
    en_cours: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=text("false")),
    )
    extrait_source: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    created_at: datetime = Field(
        default_factory=_utcnow,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("now()"),
        ),
    )
