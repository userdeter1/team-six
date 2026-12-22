"""Service append-only du journal d'audit et lecture filtrée de la timeline.

Règle stricte d'immutabilité : ce module ne contient aucune méthode `update` ni `delete`.
Les autres modules consomment uniquement `record_audit_event(...)` et ne doivent jamais
importer le modèle ORM `AuditLog`.
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import func
from sqlmodel import Session, col, select

from recrutement_api.modules.audit.errors import (
    AuditForbiddenError,
    AuditValidationError,
)
from recrutement_api.modules.audit.models import AuditDecisionMode, AuditLog, utcnow
from recrutement_api.modules.audit.ports import ActorLike, AuditScopePort
from recrutement_api.modules.audit.schemas import (
    AuditLogRead,
    AuditTimelineFilters,
    AuditTimelineResponse,
    TimelineSortOrder,
)

FULL_AUDIT_ROLES: frozenset[str] = frozenset({"drh", "admin"})
ALLOWED_DECISION_MODES: frozenset[str] = frozenset(mode.value for mode in AuditDecisionMode)


def _require_non_blank(value: str, *, field: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise AuditValidationError(
            f"Le champ '{field}' ne peut pas être vide.",
            code="AUDIT_FIELD_EMPTY",
            field=field,
        )
    return cleaned


def _to_audit_log_read(entry: AuditLog) -> AuditLogRead:
    if entry.id is None:
        raise RuntimeError("Identifiant manquant après persistance de 'audit_logs'.")
    return AuditLogRead(
        id=entry.id,
        demande_id=entry.demande_id,
        offre_id=entry.offre_id,
        entity_type=entry.entity_type,
        entity_id=entry.entity_id,
        action=entry.action,
        actor_id=entry.actor_id,
        actor_role=entry.actor_role,
        old_status=entry.old_status,
        new_status=entry.new_status,
        decision_mode=AuditDecisionMode(entry.decision_mode) if entry.decision_mode else None,
        motif=entry.motif,
        fiche_version_id=entry.fiche_version_id,
        via_ia=entry.via_ia,
        metadata_json=dict(entry.metadata_json),
        created_at=entry.created_at,
    )


def record_audit_event(
    session: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: int,
    actor: ActorLike,
    old_status: str | None = None,
    new_status: str | None = None,
    motif: str | None = None,
    demande_id: int | None = None,
    offre_id: int | None = None,
    fiche_version_id: int | None = None,
    decision_mode: str | None = None,
    via_ia: bool = False,
    metadata: Mapping[str, Any] | None = None,
) -> AuditLogRead:
    """Insère un événement immuable dans `audit_logs` sans committer la transaction appelante.

    Utilise `flush()` pour garantir l'atomicité métier + audit et retourner l'identifiant généré.
    """
    cleaned_action = _require_non_blank(action, field="action")
    cleaned_entity_type = _require_non_blank(entity_type, field="entity_type")
    cleaned_actor_role = _require_non_blank(actor.role, field="actor_role")
    cleaned_motif = motif.strip() if motif is not None and motif.strip() else None

    if decision_mode is not None and decision_mode not in ALLOWED_DECISION_MODES:
        raise AuditValidationError(
            f"Mode de décision invalide : '{decision_mode}'.",
            code="INVALID_DECISION_MODE",
            field="decision_mode",
        )

    entry = AuditLog(
        demande_id=demande_id,
        offre_id=offre_id,
        entity_type=cleaned_entity_type,
        entity_id=entity_id,
        action=cleaned_action,
        actor_id=actor.user_id,
        actor_role=cleaned_actor_role,
        old_status=old_status,
        new_status=new_status,
        decision_mode=decision_mode,
        motif=cleaned_motif,
        fiche_version_id=fiche_version_id,
        via_ia=bool(via_ia),
        metadata_json=dict(metadata) if metadata is not None else {},
        created_at=utcnow(),
    )
    session.add(entry)
    session.flush()
    return _to_audit_log_read(entry)


def _empty_timeline(filters: AuditTimelineFilters) -> AuditTimelineResponse:
    return AuditTimelineResponse(
        items=[],
        total=0,
        limit=filters.limit,
        offset=filters.offset,
        order=filters.order,
    )


def list_audit_timeline(
    session: Session,
    *,
    actor: ActorLike,
    scope_port: AuditScopePort,
    filters: AuditTimelineFilters,
) -> AuditTimelineResponse:
    """Retourne la timeline paginée d'audit filtrée selon le rôle et le périmètre."""
    role = actor.role.strip().lower()

    conditions: list[Any] = []
    if role in FULL_AUDIT_ROLES:
        pass
    elif role == "manager":
        allowed_demande_ids = sorted(
            set(scope_port.list_manager_demande_ids(session, actor.user_id))
        )
        if filters.demande_id is not None and filters.demande_id not in allowed_demande_ids:
            raise AuditForbiddenError(
                "Accès interdit : cette demande ne fait pas partie de votre périmètre.",
                code="AUDIT_DEMANDE_FORBIDDEN",
            )
        if not allowed_demande_ids:
            return _empty_timeline(filters)
        conditions.append(col(AuditLog.demande_id).in_(allowed_demande_ids))
    elif role == "recruteur":
        allowed_offre_ids = sorted(set(scope_port.list_recruteur_offre_ids(session, actor.user_id)))
        if filters.offre_id is not None and filters.offre_id not in allowed_offre_ids:
            raise AuditForbiddenError(
                "Accès interdit : cette offre ne fait pas partie de votre périmètre.",
                code="AUDIT_OFFRE_FORBIDDEN",
            )
        if not allowed_offre_ids:
            return _empty_timeline(filters)
        conditions.append(col(AuditLog.offre_id).in_(allowed_offre_ids))
    else:
        raise AuditForbiddenError(
            "Accès interdit : votre rôle ne permet pas de consulter le journal d'audit.",
            code="AUDIT_ROLE_FORBIDDEN",
        )

    if filters.demande_id is not None:
        conditions.append(col(AuditLog.demande_id) == filters.demande_id)
    if filters.offre_id is not None:
        conditions.append(col(AuditLog.offre_id) == filters.offre_id)
    if filters.entity_type is not None:
        conditions.append(col(AuditLog.entity_type) == filters.entity_type)
    if filters.actor_role is not None:
        conditions.append(col(AuditLog.actor_role) == filters.actor_role)
    if filters.action is not None:
        conditions.append(col(AuditLog.action) == filters.action)
    if filters.via_ia is not None:
        conditions.append(col(AuditLog.via_ia).is_(filters.via_ia))

    total_stmt = select(func.count()).select_from(AuditLog).where(*conditions)
    total = int(session.exec(total_stmt).one())

    if filters.order == TimelineSortOrder.DESC:
        order_clauses = (col(AuditLog.created_at).desc(), col(AuditLog.id).desc())
    else:
        order_clauses = (col(AuditLog.created_at).asc(), col(AuditLog.id).asc())

    stmt = (
        select(AuditLog)
        .where(*conditions)
        .order_by(*order_clauses)
        .offset(filters.offset)
        .limit(filters.limit)
    )
    rows = session.exec(stmt).all()
    return AuditTimelineResponse(
        items=[_to_audit_log_read(row) for row in rows],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
        order=filters.order,
    )
