"""Schémas Pydantic (contrats d'entrée/sortie) du module decisions."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from recrutement_api.modules.decisions.models import (
    DecisionMode,
    DecisionStatus,
    OpinionRole,
    OpinionType,
)


class VersionMismatchDetail(BaseModel):
    grille_version_id: int
    grille_version_numero: int
    candidature_ids: list[int]
    evaluation_ids: list[int]


class CriterionSummary(BaseModel):
    critere_id: int
    critere_libelle: str
    categorie: str
    poids: float
    nb_notes: int
    moyenne: float
    note_min: int
    note_max: int
    ecart: int
    divergence_detectee: bool


class CandidateCriterionScore(BaseModel):
    critere_id: int
    critere_libelle: str
    categorie: str
    poids: float
    moyenne: float
    note_min: int
    note_max: int
    ecart: int


class CandidateSummary(BaseModel):
    candidature_id: int
    candidat_nom: str
    grille_version_ids: list[int]
    nb_evaluations: int
    moyenne_globale: float | None
    moyenne_ponderee: float | None
    recommandations: dict[str, int]
    criteres: list[CandidateCriterionScore]


class SyntheseRead(BaseModel):
    offre_id: int
    offre_titre: str
    nb_postes: int
    offre_statut: str
    synthese_id: int | None = None
    transmise_le: datetime | None = None
    preparee_par: int | None = None
    version_mismatch_detected: bool
    versions_comparees: list[int]
    version_mismatch_details: list[VersionMismatchDetail]
    nb_evaluations_soumises: int
    entretiens_realises_total: int
    entretiens_sans_grille_ids: list[int]
    pret_pour_transmission: bool
    criteres: list[CriterionSummary]
    candidats: list[CandidateSummary]


class SyntheseTransmettreResponse(BaseModel):
    synthese_id: int
    decision_id: int
    offre_id: int
    offre_statut: str
    decision_statut: DecisionStatus
    version_mismatch_detected: bool
    versions_comparees: list[int]
    transmise_le: datetime


class AvisDecisionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    avis: OpinionType
    candidature_ids: list[int] = Field(default_factory=list)
    motif: str | None = Field(default=None, max_length=2000)


class DecisionOpinionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    decision_id: int
    role: OpinionRole
    actor_id: int
    revision_number: int
    avis: OpinionType
    candidature_ids: list[int]
    motif: str | None
    created_at: datetime


class ClotureAction(StrEnum):
    CLOTURER_RETENUE = "CLOTURER_RETENUE"
    CLOTURER_SANS_SUITE = "CLOTURER_SANS_SUITE"
    DEMANDER_COMPLEMENT = "DEMANDER_COMPLEMENT"


class ClotureDecisionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    action: ClotureAction
    decision_mode: DecisionMode | None = None
    candidature_ids_retenues: list[int] = Field(default_factory=list)
    motif_arbitrage: str | None = Field(default=None, max_length=2000)


class DecisionRead(BaseModel):
    id: int
    offre_id: int
    statut: DecisionStatus
    decision_mode: DecisionMode | None
    candidature_ids_retenues: list[int]
    motif_arbitrage: str | None
    cloturee_par: int | None
    cloturee_le: datetime | None
    created_at: datetime
    aligned: bool
    closure_ready_double_validation: bool
    opinions: list[DecisionOpinionRead]


class ClotureDecisionResponse(BaseModel):
    decision: DecisionRead
    offre_statut: str
    candidatures_retenues_ids: list[int]
    candidatures_non_retenues_ids: list[int]
    acces_evaluateurs_revoques: int
    notifications_envoyees: int
