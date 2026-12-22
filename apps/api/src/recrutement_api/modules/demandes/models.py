"""Modèles SQLModel du module demandes (Étapes 1 & 2, versioning immuable v1/v2…).

Les clés étrangères vers `departments`, `users` et `competences` sont déclarées
par nom de table (règle CONTRIBUTING.md : zéro import de models inter-modules).
Un trigger PostgreSQL empêche toute mutation sur une `fiche_version` verrouillée
(`locked_at IS NOT NULL`) ainsi que sur ses `demande_criteria`.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class DemandeStatus(StrEnum):
    BROUILLON = "BROUILLON"
    EN_EXAMEN_DRH = "EN_EXAMEN_DRH"
    PRECISION_DEMANDEE = "PRECISION_DEMANDEE"
    REFUSEE = "REFUSEE"
    OFFRE_EN_PREPARATION = "OFFRE_EN_PREPARATION"


class DemandeCause(StrEnum):
    DEPART = "depart"
    CREATION_POSTE = "creation_poste"
    HAUSSE_ACTIVITE = "hausse_activite"


class CritereCategorie(StrEnum):
    INDISPENSABLE = "INDISPENSABLE"
    FORMABLE = "FORMABLE"


class ModeVerification(StrEnum):
    CV = "cv"
    ENTRETIEN = "entretien"
    TEST = "test"
    MISE_EN_SITUATION = "mise_en_situation"


class Demande(SQLModel, table=True):
    """Besoin de recrutement exprimé par un manager. Le contenu figé vit dans `fiche_versions`."""

    __tablename__ = "demandes"
    __table_args__ = (
        CheckConstraint(
            "statut IN ('BROUILLON', 'EN_EXAMEN_DRH', 'PRECISION_DEMANDEE', "
            "'REFUSEE', 'OFFRE_EN_PREPARATION')",
            name="ck_demandes_statut",
        ),
        CheckConstraint("version_courante >= 1", name="ck_demandes_version_positive"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    department_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("departments.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    manager_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    statut: str = Field(
        default=DemandeStatus.BROUILLON.value,
        sa_column=Column(String(32), nullable=False, index=True),
    )
    version_courante: int = Field(
        default=1,
        sa_column=Column(Integer, nullable=False),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class FicheVersion(SQLModel, table=True):
    """Version historisée et immuable (après `locked_at`) d'une fiche de besoin."""

    __tablename__ = "fiche_versions"
    __table_args__ = (
        UniqueConstraint("demande_id", "numero", name="uq_fiche_versions_demande_numero"),
        CheckConstraint("numero >= 1", name="ck_fiche_versions_numero_positive"),
        CheckConstraint(
            "cause IN ('depart', 'creation_poste', 'hausse_activite')",
            name="ck_fiche_versions_cause",
        ),
        CheckConstraint(
            "cause <> 'depart' OR (poste_remplace IS NOT NULL AND btrim(poste_remplace) <> '')",
            name="ck_fiche_versions_depart_poste_remplace",
        ),
        CheckConstraint("nb_postes > 0", name="ck_fiche_versions_nb_postes_positive"),
        CheckConstraint("experience_min_mois >= 0", name="ck_fiche_versions_exp_non_negative"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    demande_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("demandes.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    numero: int = Field(
        sa_column=Column(Integer, nullable=False),
    )
    cause: str = Field(
        sa_column=Column(String(32), nullable=False),
    )
    poste_remplace: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    justification: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    intitule: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    missions: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    responsabilites: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    nb_postes: int = Field(
        sa_column=Column(SmallInteger, nullable=False),
    )
    lieux_json: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default="[]"),
    )
    experience_min_mois: int = Field(
        default=0,
        sa_column=Column(SmallInteger, nullable=False, server_default="0"),
    )
    langues_json: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default="[]"),
    )
    date_souhaitee: date | None = Field(
        default=None,
        sa_column=Column(Date, nullable=True),
    )
    type_contrat: str | None = Field(
        default=None,
        sa_column=Column(String(64), nullable=True),
    )
    locked_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    author_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class DemandeCritere(SQLModel, table=True):
    """Critère pondéré rattaché à une `fiche_version` précise."""

    __tablename__ = "demande_criteria"
    __table_args__ = (
        UniqueConstraint("fiche_version_id", "rang", name="uq_demande_criteria_version_rang"),
        CheckConstraint(
            "categorie IN ('INDISPENSABLE', 'FORMABLE')",
            name="ck_demande_criteria_categorie",
        ),
        CheckConstraint("rang >= 1", name="ck_demande_criteria_rang_positive"),
        CheckConstraint("poids > 0 AND poids <= 100", name="ck_demande_criteria_poids_range"),
        CheckConstraint(
            "mode_verification IN ('cv', 'entretien', 'test', 'mise_en_situation')",
            name="ck_demande_criteria_mode_verification",
        ),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    fiche_version_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("fiche_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    libelle: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    competence_id: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("competences.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    categorie: str = Field(
        sa_column=Column(String(32), nullable=False),
    )
    rang: int = Field(
        sa_column=Column(SmallInteger, nullable=False),
    )
    poids: Decimal = Field(
        sa_column=Column(Numeric(5, 2), nullable=False),
    )
    mode_verification: str = Field(
        sa_column=Column(String(32), nullable=False),
    )
    description: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )


class DemandePrecision(SQLModel, table=True):
    """Question ciblée DRH ⇄ réponse Manager (statut `PRECISION_DEMANDEE`, ≠ refus)."""

    __tablename__ = "demande_precisions"

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    demande_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("demandes.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    fiche_version_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("fiche_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    question: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    champ_vise: str | None = Field(
        default=None,
        sa_column=Column(String(64), nullable=True),
    )
    posee_par: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    reponse: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    repondu_le: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )
