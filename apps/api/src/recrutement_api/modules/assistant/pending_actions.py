"""Service de persistance et d'exécution idempotente `action_en_attente` (AI-05).

Garanties de sécurité (`architecture-agentique.md` & issue #25) :
- Usage unique (idempotence stricte) : impossible d'exécuter une action déjà `CONFIRMEE`,
  `ANNULEE` ou `EXPIREE` -> `PendingActionConflictError` (HTTP 409).
- Expiration automatique après 15 minutes (`PENDING_ACTION_TTL`).
- Vérification systématique `action.user_id == context.user_id` et re-vérification RBAC
  (`ROLE_TOOLS[context.role]`) au moment de l'approbation -> `PendingActionForbiddenError` (403).
- Zéro écriture métier en cas de refus (`reject_pending_action`).
- Traçabilité légale : chaque exécution confirmée enregistre `via_ia=True` dans `audit_logs`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import uuid4

from sqlmodel import Session, select

from recrutement_api.modules.assistant.context import (
    AgentUserContext,
    AssistantPermissionError,
)
from recrutement_api.modules.assistant.models import ActionEnAttente
from recrutement_api.modules.assistant.tools.act_tools import execute_confirmed_action
from recrutement_api.modules.assistant.tools.adapters import BackendToolsAdapter
from recrutement_api.modules.assistant.tools.registry import (
    ToolExecutionError,
    assert_action_tool_allowed,
    get_act_tool_schema,
)
from recrutement_api.modules.audit.service import record_audit_event

PENDING_ACTION_TTL = timedelta(minutes=15)

PendingActionStatus = Literal["EN_ATTENTE", "CONFIRMEE", "ANNULEE", "EXPIREE"]


class PendingActionError(Exception):
    """Erreur de base pour le cycle de vie de `action_en_attente`."""

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class PendingActionNotFoundError(PendingActionError):
    """Action introuvable (HTTP 404)."""

    def __init__(self, action_id: str) -> None:
        super().__init__(
            f"Aucune action en attente active ne correspond à l'identifiant '{action_id}'. "
            "L'action a peut-être déjà été consommée ou a expiré (15 min).",
            code="NOT_FOUND",
        )
        self.action_id = action_id


class PendingActionForbiddenError(PendingActionError):
    """Action appartenant à un autre utilisateur ou droits RBAC insuffisants (HTTP 403)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="FORBIDDEN")


class PendingActionConflictError(PendingActionError):
    """Action déjà confirmée, annulée ou expirée (HTTP 409 Conflict)."""

    def __init__(
        self,
        message: str,
        *,
        current_status: Literal["CONFIRMEE", "ANNULEE", "EXPIREE"],
    ) -> None:
        super().__init__(message, code=current_status)
        self.current_status = current_status


@dataclass(frozen=True, slots=True)
class PendingActionExecutionResult:
    """Résultat d'une confirmation réussie d'action en attente."""

    action: ActionEnAttente
    tool_result: dict[str, Any]
    audit_log_id: int


def _normalize_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _extract_audit_target(tool_name: str, parametres: dict[str, Any]) -> tuple[str, int]:
    """Détermine `(entity_type, entity_id)` pour l'entrée `audit_logs`."""
    if "candidature_id" in parametres and isinstance(parametres["candidature_id"], int):
        return ("candidature", parametres["candidature_id"])
    if parametres.get("candidature_ids"):
        first_id = parametres["candidature_ids"][0]
        if isinstance(first_id, int):
            return ("candidature", first_id)
    if "entretien_id" in parametres and isinstance(parametres["entretien_id"], int):
        return ("entretien", parametres["entretien_id"])
    if "offre_id" in parametres and isinstance(parametres["offre_id"], int):
        return ("offre", parametres["offre_id"])
    return (f"ai_action:{tool_name}", 0)


def create_pending_action(
    session: Session,
    *,
    context: AgentUserContext,
    thread_id: str,
    tool_name: str,
    parametres: dict[str, Any],
    effets: dict[str, Any] | None = None,
    conversation_id: int | None = None,
    ttl: timedelta = PENDING_ACTION_TTL,
    now: datetime | None = None,
) -> ActionEnAttente:
    """Valide RBAC + schéma Pydantic et persiste une `action_en_attente` (TTL 15 min)."""
    assert_action_tool_allowed(context, tool_name)
    schema = get_act_tool_schema(tool_name)
    validated_params = schema.model_validate(parametres).model_dump(mode="json")

    current_time = _normalize_utc(now or datetime.now(UTC))
    action = ActionEnAttente(
        id=uuid4().hex,
        thread_id=thread_id,
        conversation_id=conversation_id,
        user_id=context.user_id,
        tool_name=tool_name,
        parametres_json=validated_params,
        effets_json=dict(effets or {}),
        statut="EN_ATTENTE",
        expires_at=current_time + ttl,
        created_at=current_time,
    )
    session.add(action)
    session.commit()
    session.refresh(action)
    return action


def _load_and_verify_pending_action(
    session: Session,
    *,
    context: AgentUserContext,
    action_id: str,
    now: datetime,
) -> ActionEnAttente:
    # Verrou ligne PostgreSQL (`SELECT ... FOR UPDATE`) pour empêcher toute double exécution
    # concurrente (TOCTOU / double-clic) sur une même `action_en_attente`.
    action = session.exec(
        select(ActionEnAttente).where(ActionEnAttente.id == action_id).with_for_update()
    ).first()
    if action is None:
        raise PendingActionNotFoundError(action_id)

    if action.user_id != context.user_id:
        raise PendingActionForbiddenError(
            "Vous n'êtes pas autorisé à valider ou refuser l'action d'un autre utilisateur."
        )

    try:
        assert_action_tool_allowed(context, action.tool_name)
    except AssistantPermissionError as exc:
        raise PendingActionForbiddenError(exc.message) from exc

    if action.statut == "CONFIRMEE":
        raise PendingActionConflictError(
            f"L'action '{action_id}' a déjà été confirmée et exécutée (usage unique).",
            current_status="CONFIRMEE",
        )
    if action.statut == "ANNULEE":
        raise PendingActionConflictError(
            f"L'action '{action_id}' a déjà été annulée et ne peut plus être exécutée.",
            current_status="ANNULEE",
        )
    if action.statut == "EXPIREE" or now >= _normalize_utc(action.expires_at):
        if action.statut != "EXPIREE":
            action.statut = "EXPIREE"
            session.add(action)
            session.commit()
            session.refresh(action)
        raise PendingActionConflictError(
            f"L'action '{action_id}' a expiré (délai maximal de 15 minutes dépassé).",
            current_status="EXPIREE",
        )

    return action


def approve_pending_action(
    session: Session,
    *,
    context: AgentUserContext,
    action_id: str,
    comment: str | None = None,
    adapter: BackendToolsAdapter | None = None,
    now: datetime | None = None,
) -> PendingActionExecutionResult:
    """Confirme et exécute une `action_en_attente` de manière idempotente + audit `via_ia=True`."""
    current_time = _normalize_utc(now or datetime.now(UTC))
    action = _load_and_verify_pending_action(
        session,
        context=context,
        action_id=action_id,
        now=current_time,
    )

    tool_result = execute_confirmed_action(
        tool_name=action.tool_name,
        parametres=dict(action.parametres_json),
        context=context,
        session=session,
        adapter=adapter,
    )
    if not tool_result.get("ok"):
        err = tool_result.get("error") or {}
        raise ToolExecutionError(
            err.get("message", "Échec lors de l'exécution de l'action confirmée."),
            code=err.get("code", "ACTION_EXECUTION_FAILED"),
            details=err.get("details"),
        )

    action.statut = "CONFIRMEE"
    action.executed_at = current_time
    session.add(action)

    entity_type, entity_id = _extract_audit_target(action.tool_name, action.parametres_json)
    motif = comment or action.parametres_json.get("motif")
    audit_entry = record_audit_event(
        session,
        action=f"ai_action:{action.tool_name}",
        entity_type=entity_type,
        entity_id=entity_id,
        actor=context,
        old_status="EN_ATTENTE",
        new_status="CONFIRMEE",
        motif=motif if isinstance(motif, str) else None,
        via_ia=True,
        metadata={
            "action_id": action.id,
            "thread_id": action.thread_id,
            "tool_name": action.tool_name,
            "parametres": action.parametres_json,
            "effets": action.effets_json,
        },
    )

    session.commit()
    session.refresh(action)
    return PendingActionExecutionResult(
        action=action,
        tool_result=tool_result,
        audit_log_id=audit_entry.id,
    )


def reject_pending_action(
    session: Session,
    *,
    context: AgentUserContext,
    action_id: str,
    comment: str | None = None,
    now: datetime | None = None,
) -> ActionEnAttente:
    """Refuse une `action_en_attente` : passe en `ANNULEE` avec zéro écriture métier."""
    current_time = _normalize_utc(now or datetime.now(UTC))
    action = _load_and_verify_pending_action(
        session,
        context=context,
        action_id=action_id,
        now=current_time,
    )

    action.statut = "ANNULEE"
    session.add(action)
    session.commit()
    session.refresh(action)
    return action


__all__ = [
    "PENDING_ACTION_TTL",
    "ActionEnAttente",
    "PendingActionConflictError",
    "PendingActionError",
    "PendingActionExecutionResult",
    "PendingActionForbiddenError",
    "PendingActionNotFoundError",
    "PendingActionStatus",
    "approve_pending_action",
    "create_pending_action",
    "reject_pending_action",
]
