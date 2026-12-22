"""Demandes de recrutement, critères pondérés et versioning immuable (v1/v2…)."""

from recrutement_api.modules.demandes.models import (
    CritereCategorie,
    DemandeCause,
    DemandeStatus,
    ModeVerification,
)
from recrutement_api.modules.demandes.schemas import (
    DemandeCritereRead,
    DemandeDetailRead,
    FicheVersionRead,
)
from recrutement_api.modules.demandes.service import (
    compute_rank_weights,
    filter_non_refused_demande_ids,
    get_criteres_competence_map,
    get_demande_snapshot,
    get_fiche_version_criteres,
    get_fiche_version_intitule,
    get_fiche_version_numero_map,
    list_demande_ids_by_department,
    list_manager_demande_ids,
    map_demande_departments,
)

__all__ = [
    "CritereCategorie",
    "DemandeCause",
    "DemandeCritereRead",
    "DemandeDetailRead",
    "DemandeStatus",
    "FicheVersionRead",
    "ModeVerification",
    "compute_rank_weights",
    "filter_non_refused_demande_ids",
    "get_criteres_competence_map",
    "get_demande_snapshot",
    "get_fiche_version_criteres",
    "get_fiche_version_intitule",
    "get_fiche_version_numero_map",
    "list_demande_ids_by_department",
    "list_manager_demande_ids",
    "map_demande_departments",
]
