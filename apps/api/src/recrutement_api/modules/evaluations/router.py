"""Routes HTTP du module evaluations (grilles versionnées — BE-09 / issue #10).

Monté sous `/api` sans préfixe unique afin d'exposer :
- `GET  /api/entretiens/{entretien_id}/evaluation`
- `PUT  /api/entretiens/{entretien_id}/evaluation` (brouillon UI & copilote A9)
- `POST /api/entretiens/{entretien_id}/evaluation/soumettre` (RG-23 + révocation CV immédiate)
- `GET  /api/entretiens/{entretien_id}/evaluations`
- `GET  /api/evaluations`
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Query

from recrutement_api.core.db import SessionDep
from recrutement_api.modules.auth import CurrentUserDep
from recrutement_api.modules.evaluations import service
from recrutement_api.modules.evaluations.errors import EvaluationError
from recrutement_api.modules.evaluations.models import StatutEvaluation
from recrutement_api.modules.evaluations.schemas import (
    EvaluationDraftUpsert,
    EvaluationListRead,
    EvaluationRead,
    EvaluationSubmitRequest,
)

router = APIRouter(tags=["evaluations"])


def _raise_http(exc: EvaluationError) -> HTTPException:
    detail: dict[str, Any] = {
        "error": exc.message,
        "code": exc.code,
        "champ": exc.field,
    }
    if exc.details is not None:
        detail["details"] = exc.details
    return HTTPException(status_code=exc.status_code, detail=detail)


@router.get(
    "/entretiens/{entretien_id}/evaluation",
    response_model=EvaluationRead,
    summary="Consulte sa propre grille d'évaluation (brouillon ou soumise) sur un entretien",
)
def read_my_evaluation(
    entretien_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> EvaluationRead:
    try:
        return service.get_my_evaluation(session, current_user, entretien_id)
    except EvaluationError as exc:
        raise _raise_http(exc) from exc


@router.put(
    "/entretiens/{entretien_id}/evaluation",
    response_model=EvaluationRead,
    summary="Enregistre le brouillon privé de la grille d'évaluation (UI et copilote A9)",
)
def save_evaluation_draft(
    entretien_id: int,
    payload: EvaluationDraftUpsert,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> EvaluationRead:
    try:
        return service.save_evaluation_draft(session, current_user, entretien_id, payload)
    except EvaluationError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/entretiens/{entretien_id}/evaluation/soumettre",
    response_model=EvaluationRead,
    summary="Soumet la grille complète (RG-23), fige la version et révoque l'accès CV",
)
def submit_evaluation(
    entretien_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
    payload: Annotated[EvaluationSubmitRequest | None, Body()] = None,
) -> EvaluationRead:
    try:
        return service.submit_evaluation(session, current_user, entretien_id, payload)
    except EvaluationError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/entretiens/{entretien_id}/evaluations",
    response_model=EvaluationListRead,
    summary="Liste les grilles d'évaluation d'un entretien (cloisonné par rôle)",
)
def list_entretien_evaluations(
    entretien_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> EvaluationListRead:
    try:
        return service.list_entretien_evaluations(session, current_user, entretien_id)
    except EvaluationError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/evaluations",
    response_model=EvaluationListRead,
    summary="Liste paginée des évaluations avec détection de divergence de `grille_version_id`",
)
def list_evaluations(
    session: SessionDep,
    current_user: CurrentUserDep,
    offre_id: Annotated[int | None, Query(ge=1)] = None,
    candidature_id: Annotated[int | None, Query(ge=1)] = None,
    entretien_id: Annotated[int | None, Query(ge=1)] = None,
    statut: Annotated[StatutEvaluation | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=service.MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EvaluationListRead:
    try:
        return service.list_evaluations(
            session,
            current_user,
            offre_id=offre_id,
            candidature_id=candidature_id,
            entretien_id=entretien_id,
            statut=statut,
            limit=limit,
            offset=offset,
        )
    except EvaluationError as exc:
        raise _raise_http(exc) from exc
