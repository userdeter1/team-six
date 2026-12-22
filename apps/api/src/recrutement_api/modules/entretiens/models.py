"""Modèles SQLModel du module entretiens & disponibilités (Étape 7, BE-08 / issue #9).

Les clés étrangères vers `users`, `candidatures`, `candidats` et `offres` sont déclarées
par nom de table (zéro import de `models.py` inter-modules conformément à `CONTRIBUTING.md`).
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
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


def _sql_in_list(enum_cls: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_cls)


class TypeEntretien(StrEnum):
    RH = "rh"
    TECHNIQUE = "technique"
    MANAGER = "manager"
    TEST = "test"
    MISE_EN_SITUATION = "mise_en_situation"


class ModaliteEntretien(StrEnum):
    PRESENTIEL = "presentiel"
    VISIO = "visio"


class StatutEntretien(StrEnum):
    PROPOSE = "PROPOSE"
    CONFIRME = "CONFIRME"
    REPORT_A_TRAITER = "REPORT_A_TRAITER"
    REPROGRAMME = "REPROGRAMME"
    REALISE = "REALISE"
    ANNULE = "ANNULE"


class StatutProposedSlot(StrEnum):
    PROPOSE = "PROPOSE"
    ACCEPTE = "ACCEPTE"
    REFUSE = "REFUSE"
    EXPIRE = "EXPIRE"


class EvaluationAssignmentStatus(StrEnum):
    ASSIGNEE = "ASSIGNEE"
    EN_COURS = "EN_COURS"
    SOUMISE = "SOUMISE"
    REVOQUEE = "REVOQUEE"


ACTIVE_ASSIGNMENT_STATUSES: frozenset[EvaluationAssignmentStatus] = frozenset(
    {EvaluationAssignmentStatus.ASSIGNEE, EvaluationAssignmentStatus.EN_COURS}
)

ACTIVE_INTERVIEW_STATUSES: frozenset[StatutEntretien] = frozenset(
    {
        StatutEntretien.PROPOSE,
        StatutEntretien.CONFIRME,
        StatutEntretien.REPORT_A_TRAITER,
        StatutEntretien.REPROGRAMME,
    }
)


class AvailabilitySlot(SQLModel, table=True):
    """Plage de disponibilité (ou d'indisponibilité) d'un évaluateur, sans chevauchement."""

    __tablename__ = "availability_slots"
    __table_args__ = (
        CheckConstraint("fin > debut", name="ck_availability_slots_range"),
        Index("ix_availability_slots_user_debut_fin", "user_id", "debut", "fin"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    user_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    debut: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    fin: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    disponible: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=text("true")),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class Entretien(SQLModel, table=True):
    """Entretien, test ou mise en situation rattaché à une candidature et une version d'offre."""

    __tablename__ = "entretiens"
    __table_args__ = (
        CheckConstraint(
            f"type IN ({_sql_in_list(TypeEntretien)})",
            name="ck_entretiens_type",
        ),
        CheckConstraint(
            "duree_minutes > 0 AND duree_minutes <= 480",
            name="ck_entretiens_duree_minutes",
        ),
        CheckConstraint(
            f"modalite IN ({_sql_in_list(ModaliteEntretien)})",
            name="ck_entretiens_modalite",
        ),
        CheckConstraint(
            "btrim(lieu_ou_lien) <> ''",
            name="ck_entretiens_lieu_ou_lien_non_empty",
        ),
        CheckConstraint("fin > debut", name="ck_entretiens_range"),
        CheckConstraint(
            f"statut IN ({_sql_in_list(StatutEntretien)})",
            name="ck_entretiens_statut",
        ),
        Index("ix_entretiens_offre_statut", "offre_id", "statut"),
        Index("ix_entretiens_debut_fin", "debut", "fin"),
        Index("ix_entretiens_candidature_statut", "candidature_id", "statut"),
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
    offre_id: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("offres.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    offre_version_id: int = Field(
        sa_column=Column(BigInteger, nullable=False, index=True),
    )
    type: str = Field(
        sa_column=Column(String(32), nullable=False),
    )
    duree_minutes: int = Field(
        sa_column=Column(Integer, nullable=False),
    )
    modalite: str = Field(
        sa_column=Column(String(16), nullable=False),
    )
    lieu_ou_lien: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    debut: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    fin: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    statut: str = Field(
        default=StatutEntretien.PROPOSE.value,
        sa_column=Column(
            String(32),
            nullable=False,
            index=True,
            server_default=text(f"'{StatutEntretien.PROPOSE.value}'"),
        ),
    )
    consignes_candidat: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    commentaire_candidat: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    organise_par: int = Field(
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


class ProposedSlot(SQLModel, table=True):
    """Plage horaire proposée au candidat (Option B : zéro saisie libre côté candidat)."""

    __tablename__ = "proposed_slots"
    __table_args__ = (
        CheckConstraint("fin > debut", name="ck_proposed_slots_range"),
        CheckConstraint(
            f"statut IN ({_sql_in_list(StatutProposedSlot)})",
            name="ck_proposed_slots_statut",
        ),
        Index("ix_proposed_slots_entretien_statut", "entretien_id", "statut"),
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
    debut: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    fin: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    statut: str = Field(
        default=StatutProposedSlot.PROPOSE.value,
        sa_column=Column(
            String(16),
            nullable=False,
            server_default=text(f"'{StatutProposedSlot.PROPOSE.value}'"),
        ),
    )
    is_primary: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=text("false")),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class EvaluationAssignment(SQLModel, table=True):
    """Affectation d'un évaluateur à un entretien avec critères couverts et questions IA."""

    __tablename__ = "evaluation_assignments"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({_sql_in_list(EvaluationAssignmentStatus)})",
            name="ck_evaluation_assignments_status",
        ),
        Index("ix_evaluation_assignments_evaluator_status", "evaluator_id", "status"),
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
    critere_ids: list[int] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    )
    questions_json: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    )
    status: str = Field(
        default=EvaluationAssignmentStatus.ASSIGNEE.value,
        sa_column=Column(
            String(16),
            nullable=False,
            server_default=text(f"'{EvaluationAssignmentStatus.ASSIGNEE.value}'"),
        ),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class CandidateSlotToken(SQLModel, table=True):
    """Jeton sécurisé à usage unique (SHA-256) pour la réponse Option B depuis les emails."""

    __tablename__ = "candidate_slot_tokens"
    __table_args__ = (
        CheckConstraint("char_length(token_hash) = 64", name="ck_candidate_slot_tokens_hash_len"),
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
    candidat_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("candidats.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    token_hash: str = Field(
        sa_column=Column(String(64), nullable=False, unique=True),
    )
    expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    used_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )
