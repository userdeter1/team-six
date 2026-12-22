"""Routes HTTP du module organisation et endpoint transverse `/api/me/perimetre`."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from recrutement_api.core.db import SessionDep
from recrutement_api.modules.auth import (
    INTERNAL_ROLES,
    AuthenticatedUser,
    CurrentUserDep,
    UserRole,
    require_roles,
)
from recrutement_api.modules.organisation import service
from recrutement_api.modules.organisation.schemas import (
    CompetenceCreate,
    CompetenceRead,
    DepartmentCreate,
    DepartmentDetailRead,
    DepartmentListRead,
    DepartmentRead,
    DepartmentUpdate,
    EvaluatorListRead,
    PerimetreRead,
    UserCompetenceRead,
    UserCompetencesUpdate,
)

router = APIRouter(prefix="/organisation", tags=["organisation"])
me_router = APIRouter(prefix="/me", tags=["organisation"])

InternalUserDep = Annotated[AuthenticatedUser, Depends(require_roles(*INTERNAL_ROLES))]
AdminOrDrhOrgDep = Annotated[
    AuthenticatedUser,
    Depends(require_roles(UserRole.ADMIN, UserRole.DRH)),
]
EvaluatorCompetenceManagerDep = Annotated[
    AuthenticatedUser,
    Depends(require_roles(UserRole.ADMIN, UserRole.DRH, UserRole.EVALUATEUR_INTERNE)),
]
EvaluatorSearchUserDep = Annotated[
    AuthenticatedUser,
    Depends(
        require_roles(
            UserRole.EVALUATEUR_INTERNE,
            UserRole.DRH,
            UserRole.RECRUTEUR,
            UserRole.MANAGER,
            UserRole.ADMIN,
        )
    ),
]


def _raise_http(exc: service.OrganisationError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"error": exc.message, "code": exc.code},
    )


@router.get(
    "/departments",
    response_model=DepartmentListRead,
    summary="Liste paginée des départements Doxa",
)
def read_departments(
    session: SessionDep,
    _: InternalUserDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DepartmentListRead:
    return service.list_departments(session, limit=limit, offset=offset)


@router.get(
    "/departments/{department_id}",
    response_model=DepartmentDetailRead,
    summary="Détail d'un département avec son catalogue de critères",
)
def read_department_detail(
    department_id: int,
    session: SessionDep,
    _: InternalUserDep,
) -> DepartmentDetailRead:
    try:
        return service.get_department_detail(session, department_id)
    except service.OrganisationError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/evaluateurs",
    response_model=EvaluatorListRead,
    summary="Recherche paginée des évaluateurs éligibles par compétence et niveau minimal",
)
def read_evaluateurs(
    session: SessionDep,
    _: EvaluatorSearchUserDep,
    competence_id: Annotated[int | None, Query(ge=1)] = None,
    niveau_min: Annotated[int, Query(ge=0, le=5)] = service.ELIGIBLE_EVALUATOR_MIN_LEVEL,
    include_all: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EvaluatorListRead:
    return service.list_evaluateurs(
        session,
        competence_id=competence_id,
        niveau_min=niveau_min,
        include_all=include_all,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/departments",
    response_model=DepartmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Crée un département (Admin / DRH)",
)
def create_department(
    payload: DepartmentCreate,
    session: SessionDep,
    _: AdminOrDrhOrgDep,
) -> DepartmentRead:
    try:
        return service.create_department(session, payload)
    except service.OrganisationError as exc:
        raise _raise_http(exc) from exc


@router.patch(
    "/departments/{department_id}",
    response_model=DepartmentRead,
    summary="Met à jour un département (Admin / DRH)",
)
def update_department(
    department_id: int,
    payload: DepartmentUpdate,
    session: SessionDep,
    _: AdminOrDrhOrgDep,
) -> DepartmentRead:
    try:
        return service.update_department(session, department_id, payload)
    except service.OrganisationError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/competences",
    response_model=list[CompetenceRead],
    summary="Liste le référentiel des compétences",
)
def read_competences(
    session: SessionDep,
    _: InternalUserDep,
) -> list[CompetenceRead]:
    return service.list_competences(session)


@router.post(
    "/competences",
    response_model=CompetenceRead,
    status_code=status.HTTP_201_CREATED,
    summary="Ajoute une compétence au référentiel (Admin / DRH)",
)
def create_competence(
    payload: CompetenceCreate,
    session: SessionDep,
    _: AdminOrDrhOrgDep,
) -> CompetenceRead:
    try:
        return service.create_competence(session, payload)
    except service.OrganisationError as exc:
        raise _raise_http(exc) from exc


@router.put(
    "/evaluateurs/{user_id}/competences",
    response_model=list[UserCompetenceRead],
    summary="Définit les compétences (1..5) d'un évaluateur (Admin / DRH / Éval. interne)",
)
def put_user_competences(
    user_id: int,
    payload: UserCompetencesUpdate,
    session: SessionDep,
    _: EvaluatorCompetenceManagerDep,
) -> list[UserCompetenceRead]:
    try:
        return service.replace_user_competences(session, user_id, payload)
    except service.OrganisationError as exc:
        raise _raise_http(exc) from exc


@me_router.get(
    "/perimetre",
    response_model=PerimetreRead,
    summary="Résumé des droits, compétences et contexte de l'utilisateur courant (pour IA/Front)",
)
def read_my_perimetre(
    session: SessionDep,
    current_user: CurrentUserDep,
) -> PerimetreRead:
    return service.get_user_perimetre(session, current_user)
