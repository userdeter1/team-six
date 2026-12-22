"""Contrats d'entrée et de sortie Pydantic du module candidatures."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from recrutement_api.modules.candidatures.models import (
    CanalSource,
    CategorieCritere,
    MotifApplicableA,
    StatutCandidature,
    ValeurAvisManager,
)


class CandidatureSortField(StrEnum):
    SCORE_TOTAL = "score_total"
    SCORE_INDISPENSABLES = "score_indispensables"
    RECUE_LE = "recue_le"


class SortDirection(StrEnum):
    ASC = "asc"
    DESC = "desc"


class CandidatSummaryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    nom: str
    prenom: str
    telephone: str | None = None


class MotifRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    libelle: str
    applicable_a: MotifApplicableA


class CandidatureListItemRead(BaseModel):
    id: int
    offre_id: int
    candidat: CandidatSummaryRead
    canal_source: CanalSource
    statut: StatutCandidature
    pieces_manquantes: list[str]
    score_indispensables: Decimal | None = None
    score_formables: Decimal | None = None
    score_total: Decimal | None = None
    recue_le: datetime


class CandidaturePageRead(BaseModel):
    items: list[CandidatureListItemRead]
    total: int
    page: int
    page_size: int
    total_pages: int
    counts_by_statut: dict[str, int]


class CandidatureTransitionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    candidature_id: int
    de: StatutCandidature | None = None
    vers: StatutCandidature
    motif_id: int | None = None
    commentaire: str | None = None
    actor_id: int | None = None
    via_ia: bool
    created_at: datetime


class AvisManagerRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    candidature_id: int
    demande_par: int
    question: str
    avis: ValeurAvisManager | None = None
    commentaire: str | None = None
    repondu_le: datetime | None = None
    created_at: datetime


class CandidatureDetailRead(BaseModel):
    id: int
    offre_id: int
    candidat: CandidatSummaryRead
    canal_source: CanalSource
    statut: StatutCandidature
    pieces_manquantes: list[str]
    score_indispensables: Decimal | None = None
    score_formables: Decimal | None = None
    score_total: Decimal | None = None
    recue_le: datetime
    transitions: list[CandidatureTransitionRead]
    avis_manager: list[AvisManagerRead]


class MeCandidatureRead(BaseModel):
    """Vue restreinte destinée à l'espace Candidat (sans notes ni commentaires internes)."""

    id: int
    offre_id: int
    canal_source: CanalSource
    statut: StatutCandidature
    pieces_manquantes: list[str]
    recue_le: datetime
    derniere_mise_a_jour: datetime


class MeCandidaturePageRead(BaseModel):
    items: list[MeCandidatureRead]
    total: int
    page: int
    page_size: int
    total_pages: int


class CandidatureTransitionCreate(BaseModel):
    vers: StatutCandidature
    motif_id: int | None = Field(default=None, gt=0)
    motif_explicite: str | None = Field(default=None, max_length=500)
    commentaire: str | None = Field(default=None, max_length=2000)
    via_ia: bool = False

    @field_validator("motif_explicite", "commentaire")
    @classmethod
    def _strip_blank_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class AvisManagerCreate(BaseModel):
    question: str = Field(min_length=3, max_length=2000)

    @field_validator("question")
    @classmethod
    def _strip_question(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 3:
            msg = "La question doit contenir au moins 3 caractères."
            raise ValueError(msg)
        return stripped


class AvisManagerResponseUpdate(BaseModel):
    avis: ValeurAvisManager
    commentaire: str | None = Field(default=None, max_length=2000)

    @field_validator("commentaire")
    @classmethod
    def _strip_commentaire(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class CriterionScoreBreakdownRead(BaseModel):
    critere_id: str | int
    libelle: str
    categorie: CategorieCritere
    poids: Decimal
    score_brut: Decimal
    contribution: Decimal


class DeterministicScoreRead(BaseModel):
    score_indispensables: Decimal | None = None
    score_formables: Decimal | None = None
    score_total: Decimal
    details: list[CriterionScoreBreakdownRead]
