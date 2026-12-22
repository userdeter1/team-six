"""Contrats Pydantic d'entrée et de sortie du module entretiens & disponibilités.

Option B strictement verrouillée : `CandidateResponseRequest` utilise `extra="forbid"` afin
qu'aucune date ou heure arbitraire ne puisse jamais être soumise par un candidat (`422`).
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from recrutement_api.modules.entretiens.models import (
    EvaluationAssignmentStatus,
    ModaliteEntretien,
    StatutEntretien,
    StatutProposedSlot,
    TypeEntretien,
)

MIN_OPTION_B_SLOTS = 2
MAX_OPTION_B_SLOTS = 4


def _ensure_utc(value: datetime, *, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"Le champ '{field_name}' doit inclure un fuseau horaire (ISO-8601 UTC).")
    return value.astimezone(UTC)


class CandidateResponseAction(StrEnum):
    CONFIRMER = "CONFIRMER"
    CHOISIR_PLAGE = "CHOISIR_PLAGE"
    AUCUNE_PLAGE = "AUCUNE_PLAGE"


# ---------------------------------------------------------------------------
# Disponibilités
# ---------------------------------------------------------------------------


class AvailabilitySlotCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int | None = Field(default=None, ge=1)
    debut: datetime
    fin: datetime
    disponible: bool = True

    @model_validator(mode="after")
    def _validate_range(self) -> "AvailabilitySlotCreate":
        self.debut = _ensure_utc(self.debut, field_name="debut")
        self.fin = _ensure_utc(self.fin, field_name="fin")
        if self.fin <= self.debut:
            raise ValueError("L'heure de fin doit être strictement postérieure à l'heure de début.")
        return self


class AvailabilitySlotRead(BaseModel):
    id: int
    user_id: int
    debut: datetime
    fin: datetime
    disponible: bool
    created_at: datetime


class AvailabilitySlotListRead(BaseModel):
    items: list[AvailabilitySlotRead]
    total: int
    limit: int
    offset: int


# ---------------------------------------------------------------------------
# Plages proposées & affectations
# ---------------------------------------------------------------------------


class ProposedSlotCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    debut: datetime
    fin: datetime
    is_primary: bool = False

    @model_validator(mode="after")
    def _validate_range(self) -> "ProposedSlotCreate":
        self.debut = _ensure_utc(self.debut, field_name="debut")
        self.fin = _ensure_utc(self.fin, field_name="fin")
        if self.fin <= self.debut:
            raise ValueError("La fin de plage doit être strictement postérieure au début.")
        return self


class ProposedSlotRead(BaseModel):
    id: int
    entretien_id: int
    debut: datetime
    fin: datetime
    statut: StatutProposedSlot
    is_primary: bool


class EvaluationAssignmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluator_id: int = Field(ge=1)
    critere_ids: list[int] = Field(default_factory=list)
    questions_json: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _dedupe_criteres(self) -> "EvaluationAssignmentCreate":
        if any(cid < 1 for cid in self.critere_ids):
            raise ValueError("Les identifiants de critères doivent être strictement positifs.")
        # Déduplication déterministe en préservant l'ordre.
        self.critere_ids = list(dict.fromkeys(self.critere_ids))
        return self


class EvaluationAssignmentRead(BaseModel):
    id: int
    entretien_id: int
    evaluator_id: int
    evaluator_nom: str | None = None
    evaluator_email: str | None = None
    critere_ids: list[int]
    questions_json: list[dict[str, Any]]
    status: EvaluationAssignmentStatus


# ---------------------------------------------------------------------------
# Création, lecture, préparation, reprogrammation & annulation d'entretiens
# ---------------------------------------------------------------------------


class EntretienCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidature_id: int = Field(ge=1)
    offre_version_id: int | None = Field(default=None, ge=1)
    type: TypeEntretien
    duree_minutes: int | None = Field(default=None, ge=15, le=480)
    modalite: ModaliteEntretien
    lieu_ou_lien: str = Field(min_length=1, max_length=1000)
    debut: datetime
    fin: datetime
    consignes_candidat: str | None = Field(default=None, max_length=4000)
    assignments: list[EvaluationAssignmentCreate] = Field(min_length=1)
    proposed_slots: list[ProposedSlotCreate] | None = None
    auto_generate_slots: bool = True
    token_ttl_hours: int = Field(default=72, ge=1, le=720)
    via_ia: bool = False

    @model_validator(mode="after")
    def _validate_payload(self) -> "EntretienCreate":
        self.debut = _ensure_utc(self.debut, field_name="debut")
        self.fin = _ensure_utc(self.fin, field_name="fin")
        if self.fin <= self.debut:
            raise ValueError("L'heure de fin doit être strictement postérieure à l'heure de début.")
        self.lieu_ou_lien = self.lieu_ou_lien.strip()
        if not self.lieu_ou_lien:
            raise ValueError("Le lieu ou lien visio ne peut pas être vide.")
        if self.duree_minutes is None:
            computed = int((self.fin - self.debut).total_seconds() // 60)
            if computed < 15 or computed > 480:
                raise ValueError("La durée de l'entretien doit être comprise entre 15 et 480 min.")
            self.duree_minutes = computed
        eval_ids = [item.evaluator_id for item in self.assignments]
        if len(eval_ids) != len(set(eval_ids)):
            raise ValueError(
                "Un même évaluateur ne peut pas être affecté deux fois au même entretien."
            )
        if self.proposed_slots is not None and len(self.proposed_slots) > MAX_OPTION_B_SLOTS:
            raise ValueError(
                f"Option B : au plus {MAX_OPTION_B_SLOTS} plages proposées sont autorisées."
            )
        return self


class EntretienRead(BaseModel):
    id: int
    candidature_id: int
    candidat_nom: str | None = None
    offre_id: int | None
    offre_titre: str | None = None
    offre_version_id: int
    type: TypeEntretien
    duree_minutes: int
    modalite: ModaliteEntretien
    lieu_ou_lien: str
    debut: datetime
    fin: datetime
    statut: StatutEntretien
    consignes_candidat: str | None
    commentaire_candidat: str | None
    organise_par: int
    created_at: datetime
    proposed_slots: list[ProposedSlotRead]
    assignments: list[EvaluationAssignmentRead]


class PlanifiableCandidatureRead(BaseModel):
    candidature_id: int
    offre_id: int
    offre_titre: str
    candidat_nom: str
    candidat_email: str
    statut: str


class EntretienWithTokenRead(EntretienRead):
    """Réponse de création / reprogrammation exposant le jeton email une seule fois."""

    candidate_slot_token: str | None = None
    candidate_slot_token_expires_at: datetime | None = None


class CandidateSlotTokenContextRead(BaseModel):
    """Contexte sécurisé renvoyé au candidat lors de l'ouverture d'un lien email (Option B)."""

    entretien: EntretienRead
    offre_titre: str | None = None
    candidat_prenom: str | None = None
    token_expires_at: datetime


class EntretienListRead(BaseModel):
    items: list[EntretienRead]
    total: int
    limit: int
    offset: int


class CandidateResponseRequest(BaseModel):
    """Contrat strict Option B : rejette en 422 toute date/heure libre non prévue."""

    model_config = ConfigDict(extra="forbid")

    action: CandidateResponseAction
    proposed_slot_id: int | None = Field(default=None, ge=1)
    token: str | None = Field(default=None, min_length=16, max_length=256)
    commentaire: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _validate_action_fields(self) -> "CandidateResponseRequest":
        if self.action == CandidateResponseAction.CHOISIR_PLAGE and self.proposed_slot_id is None:
            raise ValueError(
                "Le champ 'proposed_slot_id' est obligatoire pour l'action CHOISIR_PLAGE."
            )
        if (
            self.action == CandidateResponseAction.AUCUNE_PLAGE
            and self.proposed_slot_id is not None
        ):
            raise ValueError(
                "Le champ 'proposed_slot_id' ne doit pas être fourni pour l'action AUCUNE_PLAGE."
            )
        if self.commentaire is not None:
            cleaned = self.commentaire.strip()
            self.commentaire = cleaned or None
        return self


class ReprogrammerEntretienRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    debut: datetime
    fin: datetime
    motif: str = Field(min_length=3, max_length=1000)
    duree_minutes: int | None = Field(default=None, ge=15, le=480)
    modalite: ModaliteEntretien | None = None
    lieu_ou_lien: str | None = Field(default=None, min_length=1, max_length=1000)
    consignes_candidat: str | None = Field(default=None, max_length=4000)
    assignments: list[EvaluationAssignmentCreate] | None = Field(default=None, min_length=1)
    proposed_slots: list[ProposedSlotCreate] | None = None
    auto_generate_slots: bool = True
    token_ttl_hours: int = Field(default=72, ge=1, le=720)
    via_ia: bool = False

    @model_validator(mode="after")
    def _validate_reschedule(self) -> "ReprogrammerEntretienRequest":
        self.debut = _ensure_utc(self.debut, field_name="debut")
        self.fin = _ensure_utc(self.fin, field_name="fin")
        if self.fin <= self.debut:
            raise ValueError("L'heure de fin doit être strictement postérieure à l'heure de début.")
        self.motif = self.motif.strip()
        if not self.motif:
            raise ValueError("Un motif de reprogrammation est obligatoire.")
        if self.lieu_ou_lien is not None:
            self.lieu_ou_lien = self.lieu_ou_lien.strip()
            if not self.lieu_ou_lien:
                raise ValueError("Le lieu ou lien visio ne peut pas être vide.")
        if self.assignments is not None:
            eval_ids = [item.evaluator_id for item in self.assignments]
            if len(eval_ids) != len(set(eval_ids)):
                raise ValueError(
                    "Un même évaluateur ne peut pas être affecté deux fois au même entretien."
                )
        if self.proposed_slots is not None and len(self.proposed_slots) > MAX_OPTION_B_SLOTS:
            raise ValueError(
                f"Option B : au plus {MAX_OPTION_B_SLOTS} plages proposées sont autorisées."
            )
        return self


class AnnulerEntretienRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    motif: str = Field(min_length=3, max_length=1000)
    via_ia: bool = False

    @model_validator(mode="after")
    def _validate_motif(self) -> "AnnulerEntretienRequest":
        self.motif = self.motif.strip()
        if not self.motif:
            raise ValueError("Un motif d'annulation est obligatoire.")
        return self


class EvaluatorPreparationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluator_id: int = Field(ge=1)
    questions_json: list[dict[str, Any]] = Field(default_factory=list)


class EntretienPreparationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluations: list[EvaluatorPreparationInput] = Field(default_factory=list)
    consignes_candidat: str | None = Field(default=None, max_length=4000)
    via_ia: bool = False

    @model_validator(mode="after")
    def _validate_non_empty(self) -> "EntretienPreparationUpdate":
        if not self.evaluations and self.consignes_candidat is None:
            raise ValueError(
                "Fournissez au moins une liste de questions ou des consignes candidat."
            )
        eval_ids = [item.evaluator_id for item in self.evaluations]
        if len(eval_ids) != len(set(eval_ids)):
            raise ValueError("Chaque évaluateur ne doit apparaître qu'une seule fois.")
        return self


# ---------------------------------------------------------------------------
# Désistement d'urgence (cas Mehdi)
# ---------------------------------------------------------------------------


class DesistementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    debut: datetime
    fin: datetime
    motif: str = Field(min_length=3, max_length=1000)
    evaluator_id: int | None = Field(default=None, ge=1)
    via_ia: bool = False

    @model_validator(mode="after")
    def _validate_desistement(self) -> "DesistementRequest":
        self.debut = _ensure_utc(self.debut, field_name="debut")
        self.fin = _ensure_utc(self.fin, field_name="fin")
        if self.fin <= self.debut:
            raise ValueError("L'heure de fin doit être strictement postérieure à l'heure de début.")
        self.motif = self.motif.strip()
        if not self.motif:
            raise ValueError("Un motif de désistement est obligatoire.")
        return self


class ImpactedEntretienRead(BaseModel):
    entretien_id: int
    candidature_id: int
    offre_id: int | None
    debut: datetime
    fin: datetime
    old_statut: StatutEntretien
    new_statut: StatutEntretien
    critere_ids: list[int]
    organise_par: int


class DesistementResponse(BaseModel):
    evaluator_id: int
    debut: datetime
    fin: datetime
    motif: str
    unavailability_slot_id: int
    impacted_count: int
    impacted_entretiens: list[ImpactedEntretienRead]


# ---------------------------------------------------------------------------
# Contraintes candidat (Agent A7)
# ---------------------------------------------------------------------------


class ContrainteSlotSummary(BaseModel):
    entretien_id: int
    slot_id: int
    debut: datetime
    fin: datetime
    statut: StatutProposedSlot


class ContrainteEntretienSummary(BaseModel):
    entretien_id: int
    type: TypeEntretien
    debut: datetime
    fin: datetime
    statut: StatutEntretien
    commentaire_candidat: str | None


class CandidatureContraintesRead(BaseModel):
    candidature_id: int
    offre_id: int
    candidat_id: int
    statut_candidature: str
    has_pending_report: bool
    entretiens_existants: list[ContrainteEntretienSummary]
    plages_acceptees: list[ContrainteSlotSummary]
    plages_refusees: list[ContrainteSlotSummary]
    commentaires_candidat: list[str]
