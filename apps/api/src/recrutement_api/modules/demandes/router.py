"""Routes HTTP du module demandes (Étapes 1 & 2, critères pondérés & versioning)."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from recrutement_api.core.db import SessionDep
from recrutement_api.modules.auth import CurrentUserDep
from recrutement_api.modules.demandes import service
from recrutement_api.modules.demandes.errors import DemandeError
from recrutement_api.modules.demandes.models import DemandeStatus
from recrutement_api.modules.demandes.schemas import (
    DemandeCreate,
    DemandeDetailRead,
    DemandeListRead,
    DemandeSuiviListRead,
    ExaminerDemandeRequest,
    FicheVersionRead,
    NewVersionRequest,
    RepondrePrecisionsRequest,
)

router = APIRouter(prefix="/demandes", tags=["demandes"])


def _raise_http(exc: DemandeError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={
            "error": exc.message,
            "code": exc.code,
            "champ": exc.field,
        },
    )


@router.post(
    "",
    response_model=DemandeDetailRead,
    status_code=status.HTTP_201_CREATED,
    summary="Crée une demande de recrutement (version v1, poids auto ou manuels)",
)
def create_demande(
    payload: DemandeCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> DemandeDetailRead:
    try:
        return service.create_demande(session, current_user, payload)
    except DemandeError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "",
    response_model=DemandeListRead,
    summary="Liste paginée des demandes filtrée par département, statut et rôle",
)
def list_demandes(
    session: SessionDep,
    current_user: CurrentUserDep,
    department_id: Annotated[int | None, Query(ge=1)] = None,
    statut: Annotated[DemandeStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DemandeListRead:
    try:
        return service.list_demandes(
            session,
            current_user,
            department_id=department_id,
            statut=statut,
            limit=limit,
            offset=offset,
        )
    except DemandeError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/suivi",
    response_model=DemandeSuiviListRead,
    summary="Suivi des demandes sur les 9 étapes, strictement filtré selon le rôle connecté",
)
def read_demandes_suivi(
    session: SessionDep,
    current_user: CurrentUserDep,
) -> DemandeSuiviListRead:
    try:
        return service.list_demandes_suivi(session, current_user)
    except DemandeError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/{demande_id}",
    response_model=DemandeDetailRead,
    summary="Détail d'une demande avec versions, critères pondérés et questions DRH",
)
def read_demande(
    demande_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> DemandeDetailRead:
    try:
        return service.get_demande_detail(session, current_user, demande_id)
    except DemandeError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/{demande_id}/versions",
    response_model=list[FicheVersionRead],
    summary="Historique complet des versions d'une demande (utilisé par A2)",
)
def read_demande_versions(
    demande_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> list[FicheVersionRead]:
    try:
        return service.list_demande_versions(session, current_user, demande_id)
    except DemandeError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/{demande_id}/soumettre",
    response_model=DemandeDetailRead,
    summary="Soumet un brouillon de demande à la DRH (RG-01 à RG-04)",
)
def soumettre_demande(
    demande_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> DemandeDetailRead:
    try:
        return service.soumettre_demande(session, current_user, demande_id)
    except DemandeError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/{demande_id}/examiner",
    response_model=DemandeDetailRead,
    summary="Examen DRH : VALIDER (fige vN), PRECISION_DEMANDEE (≠ refus) ou REFUSER",
)
def examiner_demande(
    demande_id: int,
    payload: ExaminerDemandeRequest,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> DemandeDetailRead:
    try:
        return service.examiner_demande(session, current_user, demande_id, payload)
    except DemandeError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/{demande_id}/repondre-precisions",
    response_model=DemandeDetailRead,
    summary="Répond aux questions de la DRH et crée une nouvelle version sans écraser l'ancienne",
)
def repondre_precisions(
    demande_id: int,
    payload: RepondrePrecisionsRequest,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> DemandeDetailRead:
    try:
        return service.repondre_precisions(session, current_user, demande_id, payload)
    except DemandeError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/{demande_id}/versions",
    response_model=DemandeDetailRead,
    status_code=status.HTTP_201_CREATED,
    summary="Crée une nouvelle version immuable (v2, v3…) après validation DRH",
)
def create_new_version(
    demande_id: int,
    payload: NewVersionRequest,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> DemandeDetailRead:
    try:
        return service.create_new_version_post_validation(
            session, current_user, demande_id, payload
        )
    except DemandeError as exc:
        raise _raise_http(exc) from exc
