"""Routes HTTP du module candidatures (Étapes 5 & 6)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from recrutement_api.core.db import SessionDep
from recrutement_api.modules.candidatures import service
from recrutement_api.modules.candidatures.models import (
    CanalSource,
    MotifApplicableA,
    StatutCandidature,
)
from recrutement_api.modules.candidatures.ports import (
    ActorContext,
    AuditPort,
    get_audit_port,
    get_current_actor,
)
from recrutement_api.modules.candidatures.schemas import (
    AvisManagerCreate,
    AvisManagerRead,
    AvisManagerResponseUpdate,
    CandidatureDetailRead,
    CandidaturePageRead,
    CandidatureSortField,
    CandidatureTransitionCreate,
    CandidatureTransitionRead,
    MeCandidaturePageRead,
    MotifRead,
    SortDirection,
)

# Pas de préfixe unique : l'issue #7 expose `/offres/...`, `/candidatures/...`,
# `/me/candidatures` et `/motifs` sous `/api`.
router = APIRouter(tags=["candidatures"])

ActorDep = Annotated[ActorContext, Depends(get_current_actor)]
AuditDep = Annotated[AuditPort, Depends(get_audit_port)]

INTERNAL_PIPELINE_ROLES = frozenset({"recruteur", "drh", "evaluateur_interne", "manager", "admin"})
INTERNAL_MOTIF_ROLES = frozenset(
    {"recruteur", "drh", "evaluateur_interne", "evaluateur", "manager", "admin"}
)
TRANSITION_ROLES = frozenset({"recruteur", "admin"})
AVIS_REQUEST_ROLES = frozenset({"recruteur", "drh", "admin"})
AVIS_RESPONSE_ROLES = frozenset({"manager", "admin"})


def _ensure_role(actor: ActorContext, allowed_roles: frozenset[str]) -> None:
    if actor.role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Droits insuffisants pour cette action.",
        )


@router.get(
    "/offres/{offre_id}/candidatures",
    response_model=CandidaturePageRead,
    summary="Lister les candidatures d'une offre avec recherche, filtres, tri et pagination",
)
def get_offre_candidatures(
    offre_id: int,
    session: SessionDep,
    actor: ActorDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    statut: Annotated[StatutCandidature | None, Query()] = None,
    canal_source: Annotated[CanalSource | None, Query()] = None,
    sort_by: Annotated[CandidatureSortField, Query()] = CandidatureSortField.RECUE_LE,
    sort_dir: Annotated[SortDirection, Query()] = SortDirection.DESC,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=service.MAX_PAGE_SIZE)] = 20,
) -> CandidaturePageRead:
    _ensure_role(actor, INTERNAL_PIPELINE_ROLES)
    return service.list_offre_candidatures(
        session,
        offre_id=offre_id,
        q=q,
        statut=statut,
        canal_source=canal_source,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/candidatures/{candidature_id}",
    response_model=CandidatureDetailRead,
    summary="Consulter le détail d'une candidature, ses transitions et avis manager",
)
def get_candidature(
    candidature_id: int,
    session: SessionDep,
    actor: ActorDep,
) -> CandidatureDetailRead:
    if actor.role != "candidat":
        _ensure_role(actor, INTERNAL_PIPELINE_ROLES)
    try:
        return service.get_candidature_detail(
            session,
            candidature_id=candidature_id,
            actor=actor,
        )
    except service.CandidatureNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.ForbiddenAccessError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.post(
    "/candidatures/{candidature_id}/transition",
    response_model=CandidatureTransitionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Faire évoluer le statut d'une candidature (motif obligatoire si ECARTEE)",
)
def post_candidature_transition(
    candidature_id: int,
    payload: CandidatureTransitionCreate,
    session: SessionDep,
    actor: ActorDep,
    audit_port: AuditDep,
) -> CandidatureTransitionRead:
    _ensure_role(actor, TRANSITION_ROLES)
    try:
        transition = service.transition_candidature(
            session,
            candidature_id=candidature_id,
            vers=payload.vers,
            actor=actor,
            audit_port=audit_port,
            motif_id=payload.motif_id,
            motif_explicite=payload.motif_explicite,
            commentaire=payload.commentaire,
            via_ia=payload.via_ia,
        )
    except service.CandidatureNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.InvalidTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except service.MotifRequiredError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return CandidatureTransitionRead.model_validate(transition)


@router.post(
    "/candidatures/{candidature_id}/avis-manager",
    response_model=AvisManagerRead,
    status_code=status.HTTP_201_CREATED,
    summary="Demander un avis manager non bloquant sur une candidature",
)
def post_avis_manager(
    candidature_id: int,
    payload: AvisManagerCreate,
    session: SessionDep,
    actor: ActorDep,
    audit_port: AuditDep,
) -> AvisManagerRead:
    _ensure_role(actor, AVIS_REQUEST_ROLES)
    try:
        avis = service.request_avis_manager(
            session,
            candidature_id=candidature_id,
            question=payload.question,
            actor=actor,
            audit_port=audit_port,
        )
    except service.CandidatureNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return AvisManagerRead.model_validate(avis)


@router.patch(
    "/candidatures/{candidature_id}/avis-manager/{avis_id}",
    response_model=AvisManagerRead,
    summary="Enregistrer la réponse du manager à une demande d'avis",
)
def patch_avis_manager(
    candidature_id: int,
    avis_id: int,
    payload: AvisManagerResponseUpdate,
    session: SessionDep,
    actor: ActorDep,
    audit_port: AuditDep,
) -> AvisManagerRead:
    _ensure_role(actor, AVIS_RESPONSE_ROLES)
    try:
        avis = service.respond_avis_manager(
            session,
            candidature_id=candidature_id,
            avis_id=avis_id,
            valeur_avis=payload.avis,
            commentaire=payload.commentaire,
            actor=actor,
            audit_port=audit_port,
        )
    except (service.CandidatureNotFoundError, service.AvisManagerNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return AvisManagerRead.model_validate(avis)


@router.get(
    "/me/candidatures",
    response_model=MeCandidaturePageRead,
    summary="Lister les candidatures du candidat connecté (statuts indépendants par offre)",
)
def get_me_candidatures(
    session: SessionDep,
    actor: ActorDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=service.MAX_PAGE_SIZE)] = 20,
) -> MeCandidaturePageRead:
    _ensure_role(actor, frozenset({"candidat"}))
    return service.list_me_candidatures(
        session,
        actor=actor,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/motifs",
    response_model=list[MotifRead],
    summary="Lister les motifs de référence filtrés par usage",
)
def get_motifs(
    session: SessionDep,
    actor: ActorDep,
    applicable_a: Annotated[MotifApplicableA | None, Query()] = None,
) -> list[MotifRead]:
    _ensure_role(actor, INTERNAL_MOTIF_ROLES)
    return [
        MotifRead.model_validate(motif)
        for motif in service.list_motifs(session, applicable_a=applicable_a)
    ]
