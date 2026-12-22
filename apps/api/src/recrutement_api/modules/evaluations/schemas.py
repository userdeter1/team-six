"""Schémas Pydantic d'entrée et de sortie du module evaluations (BE-09 / issue #10)."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from recrutement_api.modules.evaluations.models import (
    RecommandationEvaluation,
    StatutEvaluation,
)


class EvaluationNoteInput(BaseModel):
    """Saisie d'un critère en brouillon (note optionnelle pour A9) ou à la soumission (1..5)."""

    model_config = ConfigDict(extra="forbid")

    critere_id: int = Field(ge=1)
    note: int | None = Field(default=None, ge=1, le=5)
    observation: str = Field(default="", max_length=4000)

    @field_validator("observation")
    @classmethod
    def _clean_observation(cls, value: str) -> str:
        return value.strip()


class EvaluationDraftUpsert(BaseModel):
    """Sauvegarde brouillon d'une grille (`PUT /api/entretiens/{id}/evaluation` — UI et A9)."""

    model_config = ConfigDict(extra="forbid")

    notes: list[EvaluationNoteInput] = Field(default_factory=list, max_length=100)
    appreciation_generale: str | None = Field(default=None, max_length=5000)
    recommandation: RecommandationEvaluation | None = None
    via_ia: bool = False

    @field_validator("appreciation_generale")
    @classmethod
    def _clean_appreciation(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @model_validator(mode="after")
    def _validate_unique_criteres(self) -> "EvaluationDraftUpsert":
        seen: set[int] = set()
        for item in self.notes:
            if item.critere_id in seen:
                raise ValueError(f"Le critère {item.critere_id} apparaît en double dans la grille.")
            seen.add(item.critere_id)
        return self


class EvaluationSubmitRequest(BaseModel):
    """Charge utile optionnelle de `POST /api/entretiens/{id}/evaluation/soumettre`.

    Si les champs sont omis, le service valide et soumet le brouillon déjà enregistré.
    Si des champs sont fournis, ils sont fusionnés dans la même transaction avant validation RG-23.
    """

    model_config = ConfigDict(extra="forbid")

    notes: list[EvaluationNoteInput] | None = Field(default=None, max_length=100)
    appreciation_generale: str | None = Field(default=None, max_length=5000)
    recommandation: RecommandationEvaluation | None = None

    @field_validator("appreciation_generale")
    @classmethod
    def _clean_appreciation(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @model_validator(mode="after")
    def _validate_unique_criteres(self) -> "EvaluationSubmitRequest":
        if self.notes is None:
            return self
        seen: set[int] = set()
        for item in self.notes:
            if item.critere_id in seen:
                raise ValueError(f"Le critère {item.critere_id} apparaît en double dans la grille.")
            seen.add(item.critere_id)
        return self


class EvaluationNoteRead(BaseModel):
    critere_id: int
    critere_libelle: str | None = None
    categorie: str | None = None
    poids: Decimal | None = None
    rang: int | None = None
    note: int | None
    observation: str


class EvaluationRead(BaseModel):
    id: int
    entretien_id: int
    candidature_id: int
    offre_id: int | None
    evaluator_id: int
    grille_version_id: int
    grille_version_numero: int | None = None
    statut: StatutEvaluation
    appreciation_generale: str | None
    recommandation: RecommandationEvaluation | None
    soumise_le: datetime | None
    created_at: datetime
    updated_at: datetime
    assigned_critere_ids: list[int] = Field(default_factory=list)
    notes: list[EvaluationNoteRead] = Field(default_factory=list)
    cv_access_revoked: bool = False


class EvaluationListRead(BaseModel):
    items: list[EvaluationRead]
    total: int
    limit: int
    offset: int
    distinct_grille_version_ids: list[int] = Field(default_factory=list)
    version_divergence_detected: bool = False
