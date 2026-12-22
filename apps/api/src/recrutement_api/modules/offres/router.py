"""Routes HTTP du module offres & stratégie de diffusion (Étapes 3 & 4).

Exposition sous `/api` (sans préfixe unique afin de couvrir `/demandes/{id}/offres`,
`/offres/...`, `/cabinets` et `/canaux/historique` conformément à l'issue #5).
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from recrutement_api.core.db import SessionDep
from recrutement_api.modules.auth import CurrentUserDep
from recrutement_api.modules.offres import service
from recrutement_api.modules.offres.errors import OffreError
from recrutement_api.modules.offres.models import OffreStatus
from recrutement_api.modules.offres.schemas import (
    CabinetListRead,
    CanauxHistoriqueRead,
    DiffusionStrategyCreate,
    OffreCreate,
    OffreCriteresRead,
    OffreDetailRead,
    OffreListRead,
    OffreVersionCreate,
    ValiderStrategieRequest,
)

router = APIRouter(tags=["offres"])


def _raise_http(exc: OffreError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={
            "error": exc.message,
            "code": exc.code,
            "champ": exc.field,
        },
    )


@router.post(
    "/demandes/{demande_id}/offres",
    response_model=OffreDetailRead,
    status_code=status.HTTP_201_CREATED,
    summary="Crée une offre interne (v1) depuis une demande validée (RG-10)",
)
def create_offre(
    demande_id: int,
    payload: OffreCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> OffreDetailRead:
    try:
        return service.create_offre(session, current_user, demande_id, payload)
    except OffreError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/offres",
    response_model=OffreListRead,
    summary="Liste paginée des offres avec compteurs par statut",
)
def list_offres(
    session: SessionDep,
    current_user: CurrentUserDep,
    statut: Annotated[OffreStatus | None, Query()] = None,
    demande_id: Annotated[int | None, Query(ge=1)] = None,
    recruteur_id: Annotated[int | None, Query(ge=1)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OffreListRead:
    try:
        return service.list_offres(
            session,
            current_user,
            statut=statut,
            demande_id=demande_id,
            recruteur_id=recruteur_id,
            q=q,
            limit=limit,
            offset=offset,
        )
    except OffreError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/offres/{offre_id}",
    response_model=OffreDetailRead,
    summary="Détail d'une offre avec versions immuables et historique de stratégie",
)
def read_offre(
    offre_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> OffreDetailRead:
    try:
        return service.get_offre_detail(session, current_user, offre_id)
    except OffreError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/offres/{offre_id}/versions",
    response_model=OffreDetailRead,
    status_code=status.HTTP_201_CREATED,
    summary="Crée une nouvelle version d'offre (v2…) avec motif obligatoire (RG-13)",
)
def create_offre_version(
    offre_id: int,
    payload: OffreVersionCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> OffreDetailRead:
    try:
        return service.create_offre_version(session, current_user, offre_id, payload)
    except OffreError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/offres/{offre_id}/criteres",
    response_model=OffreCriteresRead,
    summary="Critères pondérés de l'offre, filtrables par évaluabilité en entretien (A5 & A7)",
)
def read_offre_criteres(
    offre_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
    evaluable: Annotated[bool | None, Query()] = None,
) -> OffreCriteresRead:
    try:
        return service.get_offre_criteres(session, current_user, offre_id, evaluable=evaluable)
    except OffreError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/offres/{offre_id}/strategie",
    response_model=OffreDetailRead,
    status_code=status.HTTP_201_CREATED,
    summary="Propose une stratégie multi-canaux (bloc conditionnel cabinet spécialisé)",
)
def propose_strategie(
    offre_id: int,
    payload: DiffusionStrategyCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> OffreDetailRead:
    try:
        return service.propose_diffusion_strategy(session, current_user, offre_id, payload)
    except OffreError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/offres/{offre_id}/strategie/valider",
    response_model=OffreDetailRead,
    summary="Validation DRH de la stratégie : VALIDEE ou REVISION_STRATEGIE_DEMANDEE (RG-12)",
)
def valider_strategie(
    offre_id: int,
    payload: ValiderStrategieRequest,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> OffreDetailRead:
    try:
        return service.valider_diffusion_strategy(session, current_user, offre_id, payload)
    except OffreError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/cabinets",
    response_model=CabinetListRead,
    summary="Référentiel paginé des cabinets spécialisés par spécialité et wilaya (A3 / Recruteur)",
)
def list_cabinets(
    session: SessionDep,
    current_user: CurrentUserDep,
    specialite: Annotated[str | None, Query(max_length=120)] = None,
    wilaya: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CabinetListRead:
    try:
        return service.list_cabinets(
            session,
            current_user,
            specialite=specialite,
            wilaya=wilaya,
            limit=limit,
            offset=offset,
        )
    except OffreError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/canaux/historique",
    response_model=CanauxHistoriqueRead,
    summary="Historique d'usage et d'efficacité des canaux de diffusion (A3 / Recruteur)",
)
def read_canaux_historique(
    session: SessionDep,
    current_user: CurrentUserDep,
    department_id: Annotated[int | None, Query(ge=1)] = None,
) -> CanauxHistoriqueRead:
    try:
        return service.get_canaux_historique(
            session,
            current_user,
            department_id=department_id,
        )
    except OffreError as exc:
        raise _raise_http(exc) from exc
