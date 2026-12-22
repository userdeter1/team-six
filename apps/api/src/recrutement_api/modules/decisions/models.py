"""Modèles SQLModel du module decisions (Étapes 8 & 9).

Les dépendances vers les modules externes (`offres`, `users`, `candidatures`) sont
déclarées en colonnes `BIGINT` indexées sans contrainte FK SQL tant que les migrations
BE-01 (#2), BE-04 (#5) et BE-06 (#7) ne sont pas fusionnées. La FK intra-module
`decision_opinions.decision_id -> decisions.id` est bien active en base.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class DecisionStatus(StrEnum):
    EN_DECISION_FINALE = "EN_DECISION_FINALE"
    DESACCORD_A_ARBITRER = "DESACCORD_A_ARBITRER"
    CLOTUREE_RETENUE = "CLOTUREE_RETENUE"
    CLOTUREE_SANS_SUITE = "CLOTUREE_SANS_SUITE"


TERMINAL_DECISION_STATUSES: frozenset[DecisionStatus] = frozenset(
    {DecisionStatus.CLOTUREE_RETENUE, DecisionStatus.CLOTUREE_SANS_SUITE}
)


class DecisionMode(StrEnum):
    DOUBLE_VALIDATION = "DOUBLE_VALIDATION"
    DRH_UNILATERAL_OVERRIDE = "DRH_UNILATERAL_OVERRIDE"


class OpinionRole(StrEnum):
    DRH = "drh"
    MANAGER = "manager"


class OpinionType(StrEnum):
    RETENIR = "RETENIR"
    NE_RETENIR_PERSONNE = "NE_RETENIR_PERSONNE"
    COMPLEMENT_DEMANDE = "COMPLEMENT_DEMANDE"


class Synthese(SQLModel, table=True):
    """Instantané immuable de la synthèse comparative transmise à l'Étape 8."""

    __tablename__ = "syntheses"

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    # FK logique -> offres.id (à activer après merge BE-04 #5)
    offre_id: int = Field(
        sa_column=Column(BigInteger, nullable=False, index=True),
    )
    contenu_json: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False),
    )
    version_mismatch_detected: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    versions_comparees: list[int] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default="[]"),
    )
    # FK logique -> users.id (à activer après merge BE-01 #2)
    preparee_par: int = Field(
        sa_column=Column(BigInteger, nullable=False, index=True),
    )
    transmise_le: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True, index=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class Decision(SQLModel, table=True):
    """Dossier de gouvernance de décision finale d'une offre (Étape 9)."""

    __tablename__ = "decisions"
    __table_args__ = (
        CheckConstraint(
            "statut IN ('EN_DECISION_FINALE', 'DESACCORD_A_ARBITRER', "
            "'CLOTUREE_RETENUE', 'CLOTUREE_SANS_SUITE')",
            name="ck_decisions_statut",
        ),
        CheckConstraint(
            "decision_mode IS NULL OR decision_mode IN "
            "('DOUBLE_VALIDATION', 'DRH_UNILATERAL_OVERRIDE')",
            name="ck_decisions_mode",
        ),
        CheckConstraint(
            "decision_mode <> 'DRH_UNILATERAL_OVERRIDE' OR "
            "(motif_arbitrage IS NOT NULL AND btrim(motif_arbitrage) <> '')",
            name="ck_decisions_override_motif",
        ),
        CheckConstraint(
            "statut NOT IN ('CLOTUREE_RETENUE', 'CLOTUREE_SANS_SUITE') OR "
            "(decision_mode IS NOT NULL AND cloturee_par IS NOT NULL AND cloturee_le IS NOT NULL)",
            name="ck_decisions_closure_fields",
        ),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    # FK logique -> offres.id (à activer après merge BE-04 #5)
    offre_id: int = Field(
        sa_column=Column(BigInteger, nullable=False, unique=True, index=True),
    )
    statut: str = Field(
        default=DecisionStatus.EN_DECISION_FINALE.value,
        sa_column=Column(String(32), nullable=False, index=True),
    )
    decision_mode: str | None = Field(
        default=None,
        sa_column=Column(String(32), nullable=True),
    )
    candidature_ids_retenues: list[int] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default="[]"),
    )
    motif_arbitrage: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    # FK logique -> users.id (à activer après merge BE-01 #2)
    cloturee_par: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, nullable=True, index=True),
    )
    cloturee_le: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class DecisionOpinion(SQLModel, table=True):
    """Avis historisé DRH ou Manager (append-only : aucune révision n'écrase un avis)."""

    __tablename__ = "decision_opinions"
    __table_args__ = (
        UniqueConstraint(
            "decision_id",
            "role",
            "revision_number",
            name="uq_decision_opinions_decision_role_revision",
        ),
        CheckConstraint("role IN ('drh', 'manager')", name="ck_decision_opinions_role"),
        CheckConstraint("revision_number >= 1", name="ck_decision_opinions_revision_positive"),
        CheckConstraint(
            "avis IN ('RETENIR', 'NE_RETENIR_PERSONNE', 'COMPLEMENT_DEMANDE')",
            name="ck_decision_opinions_avis",
        ),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    decision_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("decisions.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    role: str = Field(
        sa_column=Column(String(16), nullable=False),
    )
    # FK logique -> users.id (à activer après merge BE-01 #2)
    actor_id: int = Field(
        sa_column=Column(BigInteger, nullable=False, index=True),
    )
    revision_number: int = Field(
        sa_column=Column(Integer, nullable=False),
    )
    avis: str = Field(
        sa_column=Column(String(32), nullable=False),
    )
    candidature_ids: list[int] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default="[]"),
    )
    motif: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )
