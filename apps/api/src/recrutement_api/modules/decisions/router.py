"""Routes HTTP du module decisions (Étapes 8 & 9).

Les routes suivent exactement les contrats définis dans l'issue #6 :
- `GET  /api/offres/{offre_id}/synthese`
- `POST /api/offres/{offre_id}/synthese/transmettre`
- `GET  /api/offres/{offre_id}/decision`
- `POST /api/offres/{offre_id}/decision/avis`
- `POST /api/offres/{offre_id}/decision/cloturer`
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from recrutement_api.core.db import SessionDep
from recrutement_api.modules.auth import CurrentUserDep
from recrutement_api.modules.decisions import service
from recrutement_api.modules.decisions.errors import DecisionError
from recrutement_api.modules.decisions.ports import (
    AuthenticatedActor,
    DecisionPorts,
    get_default_ports,
)
from recrutement_api.modules.decisions.schemas import (
    AvisDecisionCreate,
    ClotureDecisionRequest,
    ClotureDecisionResponse,
    DecisionRead,
    SyntheseRead,
    SyntheseTransmettreResponse,
)

router = APIRouter(prefix="/offres", tags=["decisions"])


def get_current_actor(current_user: CurrentUserDep) -> AuthenticatedActor:
    """Résout l'acteur authentifié depuis le JWT vérifié (`auth.CurrentUserDep`)."""
    return AuthenticatedActor(
        user_id=current_user.id,
        role=current_user.role.value,
        department_id=current_user.department_id,
        email=current_user.email,
    )


def get_decision_ports() -> DecisionPorts:
    """Dépendance injectable des ports externes (à câbler après BE-01/02/04/09)."""
    return get_default_ports()


ActorDep = Annotated[AuthenticatedActor, Depends(get_current_actor)]
PortsDep = Annotated[DecisionPorts, Depends(get_decision_ports)]


def _raise_http(exc: DecisionError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={
            "error": exc.message,
            "code": exc.code,
            "champ": exc.field,
        },
    )


@router.get(
    "/{offre_id}/synthese",
    response_model=SyntheseRead,
    summary="Synthèse comparative des évaluations et alertes de divergence de version",
)
def read_synthese(
    offre_id: int,
    session: SessionDep,
    actor: ActorDep,
    ports: PortsDep,
) -> SyntheseRead:
    try:
        return service.get_synthese(session, ports, actor, offre_id)
    except DecisionError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/{offre_id}/synthese/transmettre",
    response_model=SyntheseTransmettreResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Transmet la synthèse à la DRH et au Manager (Recruteur uniquement)",
)
def transmettre_synthese(
    offre_id: int,
    session: SessionDep,
    actor: ActorDep,
    ports: PortsDep,
) -> SyntheseTransmettreResponse:
    try:
        return service.transmettre_synthese(session, ports, actor, offre_id)
    except DecisionError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/{offre_id}/decision",
    response_model=DecisionRead,
    summary="État courant de la décision finale et historique complet des avis",
)
def read_decision(
    offre_id: int,
    session: SessionDep,
    actor: ActorDep,
    ports: PortsDep,
) -> DecisionRead:
    try:
        return service.get_decision(session, ports, actor, offre_id)
    except DecisionError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/{offre_id}/decision/avis",
    response_model=DecisionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Soumet ou révise un avis (append-only) Manager ou DRH",
)
def post_decision_avis(
    offre_id: int,
    payload: AvisDecisionCreate,
    session: SessionDep,
    actor: ActorDep,
    ports: PortsDep,
) -> DecisionRead:
    try:
        return service.soumettre_avis(session, ports, actor, offre_id, payload)
    except DecisionError as exc:
        raise _raise_http(exc) from exc


@router.post(
    "/{offre_id}/decision/cloturer",
    response_model=ClotureDecisionResponse,
    summary="Clôture la décision (Double Validation / Override DRH) ou demande un complément",
)
def post_decision_cloturer(
    offre_id: int,
    payload: ClotureDecisionRequest,
    session: SessionDep,
    actor: ActorDep,
    ports: PortsDep,
) -> ClotureDecisionResponse:
    try:
        return service.cloturer_decision(session, ports, actor, offre_id, payload)
    except DecisionError as exc:
        raise _raise_http(exc) from exc
