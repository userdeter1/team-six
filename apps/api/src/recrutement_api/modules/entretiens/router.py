"""Routes HTTP du module entretiens & disponibilités (BE-08 / issue #9).

Monté sous `/api` sans préfixe unique afin d'exposer :
- `GET/POST /api/disponibilites`, `DELETE /api/disponibilites/{slot_id}`
- `GET/POST /api/entretiens`, `GET /api/entretiens/{entretien_id}`
- `PUT /api/entretiens/{entretien_id}/preparation`
- `POST /api/entretiens/{entretien_id}/candidat-reponse` (JWT candidat OU jeton email)
- `POST /api/entretiens/{entretien_id}/reprogrammer`
- `POST /api/entretiens/{entretien_id}/annuler`
- `POST /api/entretiens/desistement`
- `GET /api/candidatures/{candidature_id}/contraintes`
"""

from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.db import SessionDep
from recrutement_api.core.security import TokenValidationError, decode_access_token
from recrutement_api.modules.auth import AuthenticatedUser, CurrentUserDep
from recrutement_api.modules.auth.service import get_active_user, to_authenticated_user
from recrutement_api.modules.entretiens import service
from recrutement_api.modules.entretiens.errors import EntretienError
from recrutement_api.modules.entretiens.models import StatutEntretien
from recrutement_api.modules.entretiens.ports import NotificationPort, get_notification_port
from recrutement_api.modules.entretiens.schemas import (
    AnnulerEntretienRequest,
    AvailabilitySlotCreate,
    AvailabilitySlotListRead,
    AvailabilitySlotRead,
    CandidateResponseRequest,
    CandidateSlotTokenContextRead,
    CandidatureContraintesRead,
    DesistementRequest,
    DesistementResponse,
    EntretienCreate,
    EntretienListRead,
    EntretienPreparationUpdate,
    EntretienRead,
    EntretienWithTokenRead,
    PlanifiableCandidatureRead,
    ReprogrammerEntretienRequest,
)

router = APIRouter(tags=["entretiens"])

NotificationPortDep = Annotated[NotificationPort, Depends(get_notification_port)]
_optional_bearer = HTTPBearer(auto_error=False)


def _raise_http(exc: EntretienError) -> HTTPException:
    detail: dict[str, Any] = {
        "error": exc.message,
        "code": exc.code,
        "champ": exc.field,
    }
    if exc.details is not None:
        detail["details"] = exc.details
    return HTTPException(status_code=exc.status_code, detail=detail)


def get_optional_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_optional_bearer)],
    session: SessionDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthenticatedUser | None:
    """Valide le JWT s'il est fourni (401 si invalide), ou renvoie `None` pour l'auth par token."""
    if credentials is None:
        return None
    if credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Jeton d'accès invalide.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = decode_access_token(credentials.credentials, settings=settings)
    except TokenValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Jeton d'accès invalide ou expiré.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = get_active_user(session, claims.user_id)
    if user is None or user.role != claims.role:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalide.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return to_authenticated_user(user)


OptionalCurrentUserDep = Annotated[AuthenticatedUser | None, Depends(get_optional_current_user)]


# ---------------------------------------------------------------------------
# Disponibilités
# ---------------------------------------------------------------------------


@router.get(
    "/disponibilites",
    response_model=AvailabilitySlotListRead,
    summary="Liste paginée des disponibilités évaluateurs",
)
def list_disponibilites(
    session: SessionDep,
    current_user: CurrentUserDep,
    user_id: Annotated[int | None, Query(ge=1)] = None,
    evaluateur_id: Annotated[int | None, Query(ge=1)] = None,
    debut: Annotated[datetime | None, Query()] = None,
    fin: Annotated[datetime | None, Query()] = None,
    disponible: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=service.MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AvailabilitySlotListRead:
    target_user_id = user_id if user_id is not None else evaluateur_id
    try:
        return service.list_disponibilites(
            session,
            current_user,
            user_id=target_user_id,
            debut=debut,
            fin=fin,
            disponible=disponible,
            limit=limit,
            offset=offset,
        )
    except EntretienError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/disponibilites",
    response_model=AvailabilitySlotRead,
    status_code=status.HTTP_201_CREATED,
    summary="Déclare une plage de disponibilité évaluateur sans chevauchement (RG-20)",
)
def create_disponibilite(
    payload: AvailabilitySlotCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> AvailabilitySlotRead:
    try:
        return service.create_disponibilite(session, current_user, payload)
    except EntretienError as exc:
        raise _raise_http(exc) from exc


@router.delete(
    "/disponibilites/{slot_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Supprime une plage de disponibilité",
)
def delete_disponibilite(
    slot_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> Response:
    try:
        service.delete_disponibilite(session, current_user, slot_id)
    except EntretienError as exc:
        raise _raise_http(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Entretiens
# ---------------------------------------------------------------------------


@router.get(
    "/entretiens/planifiables",
    response_model=list[PlanifiableCandidatureRead],
    summary="Liste les candidatures actives planifiables avec nom du candidat et offre",
)
def read_planifiable_candidatures(
    session: SessionDep,
    current_user: CurrentUserDep,
    offre_id: Annotated[int | None, Query(ge=1)] = None,
) -> list[PlanifiableCandidatureRead]:
    try:
        return service.list_planifiable_candidatures(session, current_user, offre_id=offre_id)
    except EntretienError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/entretiens",
    response_model=EntretienListRead,
    summary="Liste paginée et filtrable des entretiens (offre, évaluateur, date, statut)",
)
def list_entretiens(
    session: SessionDep,
    current_user: CurrentUserDep,
    offre_id: Annotated[int | None, Query(ge=1)] = None,
    evaluateur_id: Annotated[int | None, Query(ge=1)] = None,
    candidature_id: Annotated[int | None, Query(ge=1)] = None,
    date_filter: Annotated[date | None, Query(alias="date")] = None,
    statut: Annotated[StatutEntretien | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=service.MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EntretienListRead:
    try:
        return service.list_entretiens(
            session,
            current_user,
            offre_id=offre_id,
            evaluateur_id=evaluateur_id,
            candidature_id=candidature_id,
            target_date=date_filter,
            statut=statut,
            limit=limit,
            offset=offset,
        )
    except EntretienError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/entretiens",
    response_model=EntretienWithTokenRead,
    status_code=status.HTTP_201_CREATED,
    summary="Planifie un entretien sans conflit avec plages Option B et jeton email sécurisé",
)
def create_entretien(
    payload: EntretienCreate,
    session: SessionDep,
    current_user: CurrentUserDep,
    notification_port: NotificationPortDep,
) -> EntretienWithTokenRead:
    try:
        return service.create_entretien(
            session,
            current_user,
            payload,
            notification_port=notification_port,
        )
    except EntretienError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/entretiens/desistement",
    response_model=DesistementResponse,
    summary="Désistement d'urgence évaluateur (cas Mehdi) : indisponibilité + entretiens impactés",
)
def declarer_desistement(
    payload: DesistementRequest,
    session: SessionDep,
    current_user: CurrentUserDep,
    notification_port: NotificationPortDep,
) -> DesistementResponse:
    try:
        return service.declarer_desistement(
            session,
            current_user,
            payload,
            notification_port=notification_port,
        )
    except EntretienError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/entretiens/slot-token/{token}",
    response_model=CandidateSlotTokenContextRead,
    summary="Consulte un entretien et ses plages Option B depuis un lien email signé (sans JWT)",
)
def read_entretien_by_slot_token(
    token: str,
    session: SessionDep,
) -> CandidateSlotTokenContextRead:
    try:
        return service.get_entretien_by_slot_token(session, token)
    except EntretienError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/entretiens/{entretien_id}",
    response_model=EntretienRead,
    summary="Détail d'un entretien (plages proposées et affectations)",
)
def read_entretien(
    entretien_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> EntretienRead:
    try:
        return service.get_entretien_detail(session, current_user, entretien_id)
    except EntretienError as exc:
        raise _raise_http(exc) from exc


@router.put(
    "/entretiens/{entretien_id}/preparation",
    response_model=EntretienRead,
    summary="Enregistre les questions d'entretien (A7/A9) et consignes de préparation",
)
def update_entretien_preparation(
    entretien_id: int,
    payload: EntretienPreparationUpdate,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> EntretienRead:
    try:
        return service.update_entretien_preparation(session, current_user, entretien_id, payload)
    except EntretienError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/entretiens/{entretien_id}/candidat-reponse",
    response_model=EntretienRead,
    summary="Réponse candidat verrouillée Option B (JWT candidat ou jeton email signé)",
)
def candidat_reponse(
    entretien_id: int,
    payload: CandidateResponseRequest,
    session: SessionDep,
    current_user: OptionalCurrentUserDep,
    notification_port: NotificationPortDep,
) -> EntretienRead:
    try:
        return service.respond_as_candidat(
            session,
            entretien_id,
            payload,
            current_user=current_user,
            notification_port=notification_port,
        )
    except EntretienError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/entretiens/{entretien_id}/reprogrammer",
    response_model=EntretienWithTokenRead,
    summary="Reprogrammation atomique d'un entretien (annule ancien créneau, révoque remplacés)",
)
def reprogrammer_entretien(
    entretien_id: int,
    payload: ReprogrammerEntretienRequest,
    session: SessionDep,
    current_user: CurrentUserDep,
    notification_port: NotificationPortDep,
) -> EntretienWithTokenRead:
    try:
        return service.reprogrammer_entretien(
            session,
            current_user,
            entretien_id,
            payload,
            notification_port=notification_port,
        )
    except EntretienError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/entretiens/{entretien_id}/annuler",
    response_model=EntretienRead,
    summary="Annule un entretien avec motif obligatoire et révoque les affectations évaluateurs",
)
def annuler_entretien(
    entretien_id: int,
    payload: AnnulerEntretienRequest,
    session: SessionDep,
    current_user: CurrentUserDep,
    notification_port: NotificationPortDep,
) -> EntretienRead:
    try:
        return service.annuler_entretien(
            session,
            current_user,
            entretien_id,
            payload,
            notification_port=notification_port,
        )
    except EntretienError as exc:
        raise _raise_http(exc) from exc


# ---------------------------------------------------------------------------
# Contraintes candidat (Agent A7)
# ---------------------------------------------------------------------------


@router.get(
    "/candidatures/{candidature_id}/contraintes",
    response_model=CandidatureContraintesRead,
    summary="Préférences, plages refusées/acceptées et reports d'un candidat (Agent A7)",
)
def get_candidature_contraintes(
    candidature_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> CandidatureContraintesRead:
    try:
        return service.get_candidature_contraintes(session, current_user, candidature_id)
    except EntretienError as exc:
        raise _raise_http(exc) from exc
