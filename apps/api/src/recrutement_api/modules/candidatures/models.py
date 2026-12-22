"""Tables SQLModel du module candidatures.

Les clés étrangères vers les modules externes (`users`, `offres`) restent
temporairement des colonnes entières indexées sans contrainte FK SQL tant que
les issues BE-01 (#2) et BE-04 (#5) ne sont pas fusionnées sur `main`.
"""

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _sql_in_list(enum_cls: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_cls)


class CanalSource(StrEnum):
    INTERNE = "INTERNE"
    PLATEFORME = "PLATEFORME"
    RESEAU_PRO = "RESEAU_PRO"
    CABINET = "CABINET"


class StatutCandidature(StrEnum):
    RECUE = "RECUE"
    EN_ANALYSE = "EN_ANALYSE"
    PRESELECTIONNEE = "PRESELECTIONNEE"
    ECARTEE = "ECARTEE"
    ENTRETIEN_PLANIFIE = "ENTRETIEN_PLANIFIE"
    REPORT_A_TRAITER = "REPORT_A_TRAITER"
    REPROGRAMME = "REPROGRAMME"
    EVALUEE = "EVALUEE"
    EN_DECISION = "EN_DECISION"
    RETENUE = "RETENUE"
    NON_RETENUE = "NON_RETENUE"


class MotifApplicableA(StrEnum):
    ECART = "ecart"
    REFUS_DEMANDE = "refus_demande"
    NON_RETENU = "non_retenu"


class ValeurAvisManager(StrEnum):
    FAVORABLE = "favorable"
    RESERVE = "reserve"
    DEFAVORABLE = "defavorable"


class CategorieCritere(StrEnum):
    INDISPENSABLE = "INDISPENSABLE"
    FORMABLE = "FORMABLE"


class Candidat(SQLModel, table=True):
    __tablename__ = "candidats"

    id: int | None = Field(default=None, primary_key=True)
    # Lien futur vers `users.id` (BE-01 #2).
    user_id: int | None = Field(default=None, index=True, nullable=True)
    email: str = Field(
        sa_column=Column(String(320), nullable=False, unique=True, index=True),
    )
    nom: str = Field(sa_column=Column(String(120), nullable=False))
    prenom: str = Field(sa_column=Column(String(120), nullable=False))
    telephone: str | None = Field(
        default=None,
        sa_column=Column(String(40), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=_utc_now,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("now()"),
        ),
    )


class Motif(SQLModel, table=True):
    __tablename__ = "motifs"
    __table_args__ = (
        CheckConstraint(
            f"applicable_a IN ({_sql_in_list(MotifApplicableA)})",
            name="ck_motifs_applicable_a",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    code: str = Field(
        sa_column=Column(String(64), nullable=False, unique=True, index=True),
    )
    libelle: str = Field(sa_column=Column(String(255), nullable=False))
    applicable_a: str = Field(
        sa_column=Column(String(32), nullable=False, index=True),
    )


class Candidature(SQLModel, table=True):
    __tablename__ = "candidatures"
    __table_args__ = (
        UniqueConstraint(
            "candidat_id",
            "offre_id",
            name="uq_candidatures_candidat_offre",
        ),
        CheckConstraint(
            f"canal_source IN ({_sql_in_list(CanalSource)})",
            name="ck_candidatures_canal_source",
        ),
        CheckConstraint(
            f"statut IN ({_sql_in_list(StatutCandidature)})",
            name="ck_candidatures_statut",
        ),
        Index("ix_candidatures_offre_statut", "offre_id", "statut"),
        Index("ix_candidatures_offre_canal", "offre_id", "canal_source"),
        Index("ix_candidatures_offre_score_total", "offre_id", "score_total"),
        Index("ix_candidatures_offre_recue_le", "offre_id", "recue_le"),
    )

    id: int | None = Field(default=None, primary_key=True)
    candidat_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("candidats.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    # Lien futur vers `offres.id` (BE-04 #5).
    offre_id: int = Field(sa_column=Column(Integer, nullable=False, index=True))
    canal_source: str = Field(sa_column=Column(String(32), nullable=False))
    statut: str = Field(
        default=StatutCandidature.RECUE.value,
        sa_column=Column(
            String(32),
            nullable=False,
            server_default=text(f"'{StatutCandidature.RECUE.value}'"),
        ),
    )
    pieces_manquantes: list[str] = Field(
        default_factory=list,
        sa_column=Column(
            JSON().with_variant(JSONB(), "postgresql"),
            nullable=False,
            server_default=text("'[]'"),
        ),
    )
    score_indispensables: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    score_formables: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    score_total: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    recue_le: datetime = Field(
        default_factory=_utc_now,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("now()"),
        ),
    )


class CandidatureTransition(SQLModel, table=True):
    __tablename__ = "candidature_transitions"

    id: int | None = Field(default=None, primary_key=True)
    candidature_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("candidatures.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    de: str | None = Field(default=None, sa_column=Column(String(32), nullable=True))
    vers: str = Field(sa_column=Column(String(32), nullable=False))
    motif_id: int | None = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("motifs.id", ondelete="RESTRICT"),
            nullable=True,
            index=True,
        ),
    )
    commentaire: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    # Lien futur vers `users.id` (BE-01 #2).
    actor_id: int | None = Field(default=None, sa_column=Column(Integer, nullable=True, index=True))
    via_ia: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=text("false")),
    )
    created_at: datetime = Field(
        default_factory=_utc_now,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("now()"),
            index=True,
        ),
    )


class AvisManager(SQLModel, table=True):
    __tablename__ = "avis_manager"
    __table_args__ = (
        CheckConstraint(
            f"avis IS NULL OR avis IN ({_sql_in_list(ValeurAvisManager)})",
            name="ck_avis_manager_avis",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    candidature_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("candidatures.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    # Lien futur vers `users.id` (BE-01 #2).
    demande_par: int = Field(sa_column=Column(Integer, nullable=False, index=True))
    question: str = Field(sa_column=Column(Text, nullable=False))
    avis: str | None = Field(default=None, sa_column=Column(String(32), nullable=True))
    commentaire: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    repondu_le: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=_utc_now,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("now()"),
        ),
    )
