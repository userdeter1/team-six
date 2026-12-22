"""Modèles SQLModel du module documents (`documents`, `document_chunks`, `experience_extraite`).

Toutes les clés étrangères externes sont déclarées par nom de table (règle CONTRIBUTING.md :
zéro import de `models.py` inter-modules). Les tables `document_chunks` (pgvector + tsvector)
et `experience_extraite` dénormalisent `offre_id` et `candidature_id` pour imposer le
pré-filtrage SQL ABAC en amont de toute recherche vectorielle ou plein texte.
"""

from datetime import UTC, date, datetime
from enum import StrEnum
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
from sqlmodel import Field, SQLModel

MAX_DOCUMENT_SIZE_BYTES = 10 * 1024 * 1024  # 10 MiB stricts
EMBEDDING_DIMENSION = 1536


def utcnow() -> datetime:
    return datetime.now(UTC)


def _sql_in_list(enum_cls: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_cls)


class DocumentType(StrEnum):
    CV = "cv"
    LETTRE = "lettre"
    DIPLOME = "diplome"
    CERTIFICAT = "certificat"
    PHOTO = "photo"
    AUTRE = "autre"


class DocumentMime(StrEnum):
    PDF = "application/pdf"
    DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    PNG = "image/png"
    JPEG = "image/jpeg"


class ExperienceType(StrEnum):
    EXPERIENCE_PRO = "experience_pro"
    FORMATION = "formation"
    PROJET = "projet"
    STAGE = "stage"


class Document(SQLModel, table=True):
    """Pièce jointe d'une candidature stockée hors dossier public sous un nom UUID."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            f"type IN ({_sql_in_list(DocumentType)})",
            name="ck_documents_type",
        ),
        CheckConstraint(
            f"mime IN ({_sql_in_list(DocumentMime)})",
            name="ck_documents_mime",
        ),
        CheckConstraint(
            f"taille_octets > 0 AND taille_octets <= {MAX_DOCUMENT_SIZE_BYTES}",
            name="ck_documents_taille_octets_range",
        ),
        CheckConstraint(
            "char_length(sha256) = 64",
            name="ck_documents_sha256_len",
        ),
        Index("ix_documents_candidature_type", "candidature_id", "type"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    candidature_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("candidatures.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    type: str = Field(
        sa_column=Column(String(32), nullable=False, index=True),
    )
    nom_fichier: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    chemin_stockage: str = Field(
        sa_column=Column(String(255), nullable=False, unique=True),
    )
    mime: str = Field(
        sa_column=Column(String(128), nullable=False),
    )
    taille_octets: int = Field(
        sa_column=Column(Integer, nullable=False),
    )
    sha256: str = Field(
        sa_column=Column(String(64), nullable=False, index=True),
    )
    texte_extrait: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    indexe_le: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("now()"),
        ),
    )


class DocumentChunk(SQLModel, table=True):
    """Passage de document vectorisé (`pgvector`) et indexé plein texte (`tsvector`) pour le RAG."""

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
        sa_column=Column(
            BigInteger,
            ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    offre_id: int = Field(
        sa_column=Column(BigInteger, nullable=False, index=True),
    )
    candidature_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("candidatures.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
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
        default_factory=utcnow,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("now()"),
        ),
    )


class ExperienceExtraite(SQLModel, table=True):
    """Expérience, formation, projet ou stage extrait à l'import d'un CV (anti-piège 2 jours)."""

    __tablename__ = "experience_extraite"
    __table_args__ = (
        CheckConstraint(
            f"type IN ({_sql_in_list(ExperienceType)})",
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
    document_id: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),
    )
    candidature_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("candidatures.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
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
        default_factory=utcnow,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("now()"),
        ),
    )
