"""Modèles SQLModel du module offres & stratégie de diffusion (Étapes 3 & 4).

Les clés étrangères vers `demandes`, `fiche_versions` et `users` sont déclarées par
nom de table (règle CONTRIBUTING.md : zéro import de `models.py` inter-modules).
Un trigger PostgreSQL interdit toute mutation (`UPDATE` / `DELETE`) sur `offre_versions`
afin de garantir le versioning immuable `v1`, `v2`… (RG-13).
"""

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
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
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


def _sql_in_list(enum_cls: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_cls)


class OffreStatus(StrEnum):
    OFFRE_EN_PREPARATION = "OFFRE_EN_PREPARATION"
    STRATEGIE_A_VALIDER = "STRATEGIE_A_VALIDER"
    REVISION_STRATEGIE_DEMANDEE = "REVISION_STRATEGIE_DEMANDEE"
    OUVERTE_PRESELECTION = "OUVERTE_PRESELECTION"
    EN_EVALUATION = "EN_EVALUATION"
    EN_SYNTHESE = "EN_SYNTHESE"
    EN_DECISION_FINALE = "EN_DECISION_FINALE"
    DESACCORD_A_ARBITRER = "DESACCORD_A_ARBITRER"
    CLOTUREE_RETENUE = "CLOTUREE_RETENUE"
    CLOTUREE_SANS_SUITE = "CLOTUREE_SANS_SUITE"


CLOSED_OFFRE_STATUSES: frozenset[OffreStatus] = frozenset(
    {OffreStatus.CLOTUREE_RETENUE, OffreStatus.CLOTUREE_SANS_SUITE}
)

OPEN_OFFRE_STATUSES: frozenset[OffreStatus] = frozenset(
    {
        OffreStatus.OUVERTE_PRESELECTION,
        OffreStatus.EN_EVALUATION,
        OffreStatus.EN_SYNTHESE,
        OffreStatus.EN_DECISION_FINALE,
        OffreStatus.DESACCORD_A_ARBITRER,
    }
)


class CanalDiffusion(StrEnum):
    DIFFUSION_INTERNE = "DIFFUSION_INTERNE"
    PLATEFORME_EMPLOI = "PLATEFORME_EMPLOI"
    RESEAUX_PROFESSIONNELS = "RESEAUX_PROFESSIONNELS"
    CABINET_SPECIALISE = "CABINET_SPECIALISE"


class StrategieStatus(StrEnum):
    PROPOSEE = "PROPOSEE"
    VALIDEE = "VALIDEE"
    REVISION_STRATEGIE_DEMANDEE = "REVISION_STRATEGIE_DEMANDEE"


class TypePieceRequise(StrEnum):
    CV = "cv"
    LETTRE = "lettre"
    DIPLOME = "diplome"
    CERTIFICAT = "certificat"
    AUTRE = "autre"


class Offre(SQLModel, table=True):
    """Offre d'emploi interne liée à une demande validée et sa `fiche_version_id` figée."""

    __tablename__ = "offres"
    __table_args__ = (
        CheckConstraint(
            f"statut IN ({_sql_in_list(OffreStatus)})",
            name="ck_offres_statut",
        ),
        CheckConstraint("version_courante >= 1", name="ck_offres_version_positive"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    demande_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("demandes.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    recruteur_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    fiche_version_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("fiche_versions.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    statut: str = Field(
        default=OffreStatus.OFFRE_EN_PREPARATION.value,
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


class OffreVersion(SQLModel, table=True):
    """Version historisée et immuable (v1, v2…) du contenu d'une offre."""

    __tablename__ = "offre_versions"
    __table_args__ = (
        UniqueConstraint("offre_id", "numero", name="uq_offre_versions_offre_numero"),
        CheckConstraint("numero >= 1", name="ck_offre_versions_numero_positive"),
        CheckConstraint(
            "numero = 1 OR (motif_modification IS NOT NULL AND btrim(motif_modification) <> '')",
            name="ck_offre_versions_motif_required",
        ),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    offre_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("offres.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    numero: int = Field(
        sa_column=Column(Integer, nullable=False),
    )
    fiche_version_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("fiche_versions.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    intitule: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    missions: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    lieu: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    qualifications: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    conditions: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    pieces_requises: list[str] = Field(
        default_factory=lambda: [TypePieceRequise.CV.value],
        sa_column=Column(ARRAY(Text), nullable=False, server_default="{cv}"),
    )
    motif_modification: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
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


class Cabinet(SQLModel, table=True):
    """Référentiel interne des cabinets spécialisés (décision cadrage D4)."""

    __tablename__ = "cabinets"
    __table_args__ = (
        CheckConstraint("missions_realisees >= 0", name="ck_cabinets_missions_non_negative"),
        CheckConstraint(
            "taux_reussite IS NULL OR (taux_reussite >= 0 AND taux_reussite <= 100)",
            name="ck_cabinets_taux_reussite_range",
        ),
        Index("ix_cabinets_specialites_gin", "specialites", postgresql_using="gin"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    nom: str = Field(
        sa_column=Column(Text, nullable=False, index=True),
    )
    wilaya: str | None = Field(
        default=None,
        sa_column=Column(String(120), nullable=True, index=True),
    )
    specialites: list[str] = Field(
        default_factory=list,
        sa_column=Column(ARRAY(Text), nullable=False, server_default="{}"),
    )
    contact_email: str | None = Field(
        default=None,
        sa_column=Column(String(320), nullable=True),
    )
    missions_realisees: int = Field(
        default=0,
        sa_column=Column(Integer, nullable=False, server_default="0"),
    )
    taux_reussite: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )


class DiffusionStrategy(SQLModel, table=True):
    """Proposition et validation DRH d'une stratégie multi-canaux (Étape 4)."""

    __tablename__ = "diffusion_strategies"
    __table_args__ = (
        CheckConstraint(
            "cardinality(canaux) >= 1", name="ck_diffusion_strategies_canaux_non_empty"
        ),
        CheckConstraint(
            "canaux <@ ARRAY["
            "'DIFFUSION_INTERNE', 'PLATEFORME_EMPLOI', "
            "'RESEAUX_PROFESSIONNELS', 'CABINET_SPECIALISE'"
            "]::text[]",
            name="ck_diffusion_strategies_canaux_values",
        ),
        CheckConstraint(
            f"statut IN ({_sql_in_list(StrategieStatus)})",
            name="ck_diffusion_strategies_statut",
        ),
        CheckConstraint(
            "statut <> 'REVISION_STRATEGIE_DEMANDEE' OR "
            "(motif_revision IS NOT NULL AND btrim(motif_revision) <> '')",
            name="ck_diffusion_strategies_motif_revision_required",
        ),
        CheckConstraint(
            "NOT ('CABINET_SPECIALISE' = ANY(canaux)) OR ("
            "(cabinet_id IS NOT NULL OR "
            "(cabinet_nom_ou_type IS NOT NULL AND btrim(cabinet_nom_ou_type) <> '')) "
            "AND motif_penurie IS NOT NULL AND btrim(motif_penurie) <> '' "
            "AND delai_budget_indicatif IS NOT NULL AND btrim(delai_budget_indicatif) <> ''"
            ")",
            name="ck_diffusion_strategies_cabinet_conditional",
        ),
        Index("ix_diffusion_strategies_canaux_gin", "canaux", postgresql_using="gin"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    offre_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("offres.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    canaux: list[str] = Field(
        sa_column=Column(ARRAY(Text), nullable=False),
    )
    justification: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    cabinet_id: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("cabinets.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    cabinet_nom_ou_type: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    motif_penurie: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    delai_budget_indicatif: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    statut: str = Field(
        default=StrategieStatus.PROPOSEE.value,
        sa_column=Column(String(32), nullable=False, index=True),
    )
    motif_revision: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    proposee_par: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    validee_par: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=True,
            index=True,
        ),
    )
    validee_le: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )
