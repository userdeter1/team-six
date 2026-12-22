"""Schémas Pydantic (contrats d'entrée et de sortie) du module offres & stratégie."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from recrutement_api.modules.demandes import CritereCategorie, ModeVerification
from recrutement_api.modules.offres.models import (
    CanalDiffusion,
    OffreStatus,
    StrategieStatus,
    TypePieceRequise,
)


def _dedupe_preserving_order[T](values: list[T]) -> list[T]:
    seen: set[T] = set()
    result: list[T] = []
    for item in values:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


class OffreContentInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    fiche_version_id: int | None = Field(default=None, ge=1)
    intitule: str = Field(min_length=1, max_length=255)
    missions: str = Field(min_length=1, max_length=8000)
    lieu: str = Field(min_length=1, max_length=255)
    qualifications: str = Field(min_length=1, max_length=8000)
    conditions: str = Field(min_length=1, max_length=4000)
    pieces_requises: list[TypePieceRequise] = Field(
        default_factory=lambda: [TypePieceRequise.CV],
        min_length=1,
    )

    @field_validator("pieces_requises", mode="before")
    @classmethod
    def _normalize_pieces(cls, value: object) -> object:
        if isinstance(value, list):
            return [item.strip().lower() if isinstance(item, str) else item for item in value]
        return value

    @field_validator("pieces_requises")
    @classmethod
    def _dedupe_pieces(cls, value: list[TypePieceRequise]) -> list[TypePieceRequise]:
        return _dedupe_preserving_order(value)


class OffreCreate(OffreContentInput):
    """Création d'une offre (`v1`) depuis une demande validée (`OFFRE_EN_PREPARATION`)."""


class OffreVersionCreate(OffreContentInput):
    """Création d'une nouvelle version immuable (`v2`…) avec motif obligatoire (RG-13)."""

    motif_modification: str = Field(min_length=3, max_length=2000)


class DiffusionStrategyCreate(BaseModel):
    """Proposition de stratégie multi-canaux par le Recruteur (Étape 4)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    canaux: list[CanalDiffusion] = Field(min_length=1)
    justification: str = Field(min_length=5, max_length=4000)
    cabinet_id: int | None = Field(default=None, ge=1)
    cabinet_nom_ou_type: str | None = Field(default=None, max_length=255)
    motif_penurie: str | None = Field(default=None, max_length=2000)
    delai_budget_indicatif: str | None = Field(default=None, max_length=500)

    @field_validator("canaux")
    @classmethod
    def _dedupe_canaux(cls, value: list[CanalDiffusion]) -> list[CanalDiffusion]:
        return _dedupe_preserving_order(value)


class StrategieValidationDecision(StrEnum):
    VALIDER = "VALIDER"
    REVISION_STRATEGIE_DEMANDEE = "REVISION_STRATEGIE_DEMANDEE"


class ValiderStrategieRequest(BaseModel):
    """Décision DRH sur une stratégie proposée : validation ou demande de révision."""

    model_config = ConfigDict(str_strip_whitespace=True)

    decision: StrategieValidationDecision
    motif_revision: str | None = Field(default=None, max_length=2000)


class OffreVersionRead(BaseModel):
    id: int
    offre_id: int
    numero: int
    fiche_version_id: int
    intitule: str
    missions: str
    lieu: str
    qualifications: str
    conditions: str
    pieces_requises: list[TypePieceRequise]
    motif_modification: str | None
    author_id: int
    created_at: datetime


class CabinetRead(BaseModel):
    id: int
    nom: str
    wilaya: str | None
    specialites: list[str]
    contact_email: str | None
    missions_realisees: int
    taux_reussite: Decimal | None


class CabinetListRead(BaseModel):
    items: list[CabinetRead]
    total: int
    limit: int
    offset: int


class DiffusionStrategyRead(BaseModel):
    id: int
    offre_id: int
    canaux: list[CanalDiffusion]
    justification: str
    cabinet_id: int | None
    cabinet_nom_ou_type: str | None
    motif_penurie: str | None
    delai_budget_indicatif: str | None
    statut: StrategieStatus
    motif_revision: str | None
    proposee_par: int
    validee_par: int | None
    validee_le: datetime | None
    created_at: datetime


class OffreSummaryRead(BaseModel):
    id: int
    demande_id: int
    department_id: int | None
    recruteur_id: int
    fiche_version_id: int
    statut: OffreStatus
    statut_libelle: str
    version_courante: int
    intitule_courant: str
    lieu_courant: str
    canaux_courants: list[CanalDiffusion]
    strategie_statut: StrategieStatus | None
    public_apply_url: str = ""
    created_at: datetime


class OffreListRead(BaseModel):
    items: list[OffreSummaryRead]
    total: int
    limit: int
    offset: int
    counts_by_status: dict[str, int]


class OffreDetailRead(BaseModel):
    id: int
    demande_id: int
    department_id: int | None
    recruteur_id: int
    fiche_version_id: int
    statut: OffreStatus
    statut_libelle: str
    version_courante: int
    public_apply_url: str = ""
    created_at: datetime
    current_version: OffreVersionRead
    versions: list[OffreVersionRead]
    strategie_courante: DiffusionStrategyRead | None
    strategies: list[DiffusionStrategyRead]


class OffreCritereRead(BaseModel):
    id: int
    fiche_version_id: int
    libelle: str
    competence_id: int | None
    categorie: CritereCategorie
    rang: int
    poids: Decimal
    mode_verification: ModeVerification
    evaluable_en_entretien: bool
    description: str | None


class OffreCriteresRead(BaseModel):
    offre_id: int
    demande_id: int
    fiche_version_id: int
    offre_version_courante: int
    evaluable_filter: bool | None
    total: int
    criteres: list[OffreCritereRead]


class CanalHistoriqueItem(BaseModel):
    canal: CanalDiffusion
    nb_strategies_proposees: int
    nb_strategies_validees: int
    nb_revisions_demandees: int
    nb_candidatures: int
    nb_preselectionnees: int
    nb_retenues: int
    taux_preselection: Decimal | None
    taux_embauche: Decimal | None


class CanauxHistoriqueRead(BaseModel):
    department_id: int | None
    total_offres: int
    total_strategies: int
    items: list[CanalHistoriqueItem]
