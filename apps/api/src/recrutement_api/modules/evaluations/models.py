"""Modèles SQLModel du module évaluations versionnées (Étape 7, BE-09 / issue #10).

Les clés étrangères vers `entretiens`, `users`, `fiche_versions` et `demande_criteria`
sont déclarées par nom de table (zéro import de `models.py` inter-modules, cf. CONTRIBUTING.md).
"""

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


def _sql_in_list(enum_cls: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_cls)


class StatutEvaluation(StrEnum):
    BROUILLON = "BROUILLON"
    SOUMISE = "SOUMISE"


class RecommandationEvaluation(StrEnum):
    FAVORABLE = "favorable"
    RESERVE = "reserve"
    DEFAVORABLE = "defavorable"


class Evaluation(SQLModel, table=True):
    """Grille d'évaluation remplie par un évaluateur pour un entretien, figée sur une version."""

    __tablename__ = "evaluations"
    __table_args__ = (
        UniqueConstraint("entretien_id", "evaluator_id", name="uq_evaluations_entretien_evaluator"),
        CheckConstraint(
            f"statut IN ({_sql_in_list(StatutEvaluation)})",
            name="ck_evaluations_statut",
        ),
        CheckConstraint(
            (
                "recommandation IS NULL OR recommandation IN "
                f"({_sql_in_list(RecommandationEvaluation)})"
            ),
            name="ck_evaluations_recommandation",
        ),
        CheckConstraint(
            "statut <> 'SOUMISE' OR soumise_le IS NOT NULL",
            name="ck_evaluations_soumise_le_required",
        ),
        Index("ix_evaluations_evaluator_statut", "evaluator_id", "statut"),
        Index("ix_evaluations_grille_version_statut", "grille_version_id", "statut"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    entretien_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("entretiens.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    evaluator_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    grille_version_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("fiche_versions.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    statut: str = Field(
        default=StatutEvaluation.BROUILLON.value,
        sa_column=Column(
            String(16),
            nullable=False,
            index=True,
            server_default=text(f"'{StatutEvaluation.BROUILLON.value}'"),
        ),
    )
    appreciation_generale: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    recommandation: str | None = Field(
        default=None,
        sa_column=Column(String(16), nullable=True),
    )
    soumise_le: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )
    updated_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class EvaluationNote(SQLModel, table=True):
    """Note (1..5) et observation structurée par critère assigné sur une grille d'évaluation."""

    __tablename__ = "evaluation_notes"
    __table_args__ = (
        CheckConstraint(
            "note IS NULL OR (note >= 1 AND note <= 5)",
            name="ck_evaluation_notes_note_range",
        ),
    )

    evaluation_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("evaluations.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
            index=True,
        ),
    )
    critere_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("demande_criteria.id", ondelete="RESTRICT"),
            primary_key=True,
            nullable=False,
            index=True,
        ),
    )
    note: int | None = Field(
        default=None,
        sa_column=Column(SmallInteger, nullable=True),
    )
    observation: str = Field(
        default="",
        sa_column=Column(Text, nullable=False, server_default=text("''")),
    )
