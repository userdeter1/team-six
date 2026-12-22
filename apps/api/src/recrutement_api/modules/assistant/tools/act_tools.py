"""Outils LangChain d'Action (Type A) — appelables UNIQUEMENT après confirmation humaine.

Invariant de sécurité (`architecture-agentique.md` & issue #25) :
- Aucun outil de `act_tools.py` n'est lié directement à une boucle LLM libre.
- Chaque outil exige un jeton interne `_CONFIRMED_ACTION_KEY` injecté exclusivement par
  `execute_confirmed_action(...)` après validation de `action_en_attente`.
- Toute tentative d'appel direct sans confirmation humaine échoue fermé avec le code
  structuré `CONFIRMATION_REQUIRED`.
"""

from __future__ import annotations

from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlmodel import Session

from recrutement_api.modules.assistant.context import (
    CONFIGURABLE_CONTEXT_KEY,
    AgentUserContext,
    extract_user_context,
)
from recrutement_api.modules.assistant.tools.adapters import (
    CONFIGURABLE_ADAPTER_KEY,
    CONFIGURABLE_SESSION_KEY,
    BackendToolsAdapter,
    resolve_db_session,
    resolve_tools_adapter,
)
from recrutement_api.modules.assistant.tools.registry import (
    ToolExecutionError,
    assert_action_tool_allowed,
    safe_execute_tool,
)

# Marqueur interne privé : seul `execute_confirmed_action` peut le placer dans `configurable`.
_CONFIRMED_ACTION_MARKER = object()
_CONFIRMED_ACTION_KEY = "_confirmed_action_marker"


def _assert_human_confirmation(config: RunnableConfig, tool_name: str) -> None:
    configurable = config.get("configurable") or {}
    if configurable.get(_CONFIRMED_ACTION_KEY) is not _CONFIRMED_ACTION_MARKER:
        raise ToolExecutionError(
            f"L'outil d'action '{tool_name}' ne peut pas être exécuté directement sans "
            "confirmation humaine préalable via `action_en_attente`.",
            code="CONFIRMATION_REQUIRED",
        )


# ---------------------------------------------------------------------------
# Schémas Pydantic de validation des paramètres (Type A)
# ---------------------------------------------------------------------------


class TransitionCandidateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidature_id: int = Field(gt=0, description="Identifiant de la candidature.")
    vers: str = Field(min_length=2, max_length=64, description="Statut cible.")
    motif: str = Field(min_length=3, max_length=1000, description="Motif de la transition.")


class RequestManagerOpinionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidature_ids: list[int] = Field(
        min_length=1,
        max_length=50,
        description="Candidatures concernées par la demande d'avis.",
    )
    question: str = Field(
        min_length=5,
        max_length=1000,
        description="Question précise adressée au manager.",
    )


class ProposeScheduleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planning: list[dict[str, Any]] = Field(
        min_length=1,
        max_length=100,
        description="Liste des créneaux d'entretien validés à proposer.",
    )


class RescheduleInterviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entretien_id: int = Field(gt=0, description="Identifiant de l'entretien.")
    nouveau_creneau: str | None = Field(
        default=None,
        max_length=120,
        description="Nouveau créneau ISO-8601 (optionnel si seul l'évaluateur change).",
    )
    nouvel_evaluateur_id: int | None = Field(
        default=None,
        gt=0,
        description="Nouvel évaluateur (optionnel si seul le créneau change).",
    )
    motif: str = Field(min_length=3, max_length=1000, description="Motif de la reprogrammation.")

    @model_validator(mode="after")
    def _require_at_least_one_change(self) -> RescheduleInterviewInput:
        if self.nouveau_creneau is None and self.nouvel_evaluateur_id is None:
            raise ValueError(
                "Au moins un champ parmi `nouveau_creneau` ou `nouvel_evaluateur_id` est requis."
            )
        return self


class CancelInterviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entretien_id: int = Field(gt=0, description="Identifiant de l'entretien à annuler.")
    motif: str = Field(min_length=3, max_length=1000, description="Motif obligatoire d'annulation.")


class SaveInterviewQuestionsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entretien_id: int = Field(gt=0, description="Identifiant de l'entretien.")
    questions: list[dict[str, Any]] = Field(
        min_length=1,
        max_length=50,
        description="Questions de préparation brouillon.",
    )


class DeclareUnavailabilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: str = Field(min_length=2, max_length=120, description="Date ou plage d'indisponibilité.")
    motif: str = Field(min_length=3, max_length=1000, description="Motif du désistement.")
    evaluateur_id: int | None = Field(default=None, gt=0, description="Évaluateur concerné.")
    entretien_ids: list[int] | None = Field(
        default=None,
        max_length=50,
        description="Identifiants des entretiens impactés.",
    )


# ---------------------------------------------------------------------------
# Outils @tool (Type A — Action confirmée uniquement)
# ---------------------------------------------------------------------------


@tool("transition_candidate", args_schema=TransitionCandidateInput)
def transition_candidate(
    candidature_id: int,
    vers: str,
    motif: str,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Change le statut d'une candidature après confirmation humaine."""

    def _run() -> dict[str, Any]:
        _assert_human_confirmation(config, "transition_candidate")
        ctx = extract_user_context(config)
        assert_action_tool_allowed(ctx, "transition_candidate")
        adapter = resolve_tools_adapter(config)
        return adapter.transition_candidate(
            ctx,
            candidature_id=candidature_id,
            vers=vers,
            motif=motif,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("transition_candidate", _run)


@tool("request_manager_opinion", args_schema=RequestManagerOpinionInput)
def request_manager_opinion(
    candidature_ids: list[int],
    question: str,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Sollicite l'avis du manager sur une ou plusieurs candidatures après confirmation."""

    def _run() -> dict[str, Any]:
        _assert_human_confirmation(config, "request_manager_opinion")
        ctx = extract_user_context(config)
        assert_action_tool_allowed(ctx, "request_manager_opinion")
        adapter = resolve_tools_adapter(config)
        return adapter.request_manager_opinion(
            ctx,
            candidature_ids=candidature_ids,
            question=question,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("request_manager_opinion", _run)


@tool("propose_schedule", args_schema=ProposeScheduleInput)
def propose_schedule(
    planning: list[dict[str, Any]],
    config: RunnableConfig,
) -> dict[str, Any]:
    """Crée les entretiens proposés et envoie les notifications après confirmation."""

    def _run() -> dict[str, Any]:
        _assert_human_confirmation(config, "propose_schedule")
        ctx = extract_user_context(config)
        assert_action_tool_allowed(ctx, "propose_schedule")
        adapter = resolve_tools_adapter(config)
        return adapter.propose_schedule(
            ctx,
            planning=planning,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("propose_schedule", _run)


@tool("reschedule_interview", args_schema=RescheduleInterviewInput)
def reschedule_interview(
    entretien_id: int,
    motif: str,
    config: RunnableConfig,
    nouveau_creneau: str | None = None,
    nouvel_evaluateur_id: int | None = None,
) -> dict[str, Any]:
    """Reprogramme un entretien après confirmation humaine."""

    def _run() -> dict[str, Any]:
        _assert_human_confirmation(config, "reschedule_interview")
        ctx = extract_user_context(config)
        assert_action_tool_allowed(ctx, "reschedule_interview")
        adapter = resolve_tools_adapter(config)
        return adapter.reschedule_interview(
            ctx,
            entretien_id=entretien_id,
            nouveau_creneau=nouveau_creneau,
            nouvel_evaluateur_id=nouvel_evaluateur_id,
            motif=motif,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("reschedule_interview", _run)


@tool("cancel_interview", args_schema=CancelInterviewInput)
def cancel_interview(
    entretien_id: int,
    motif: str,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Annule un entretien avec motif obligatoire après confirmation humaine."""

    def _run() -> dict[str, Any]:
        _assert_human_confirmation(config, "cancel_interview")
        ctx = extract_user_context(config)
        assert_action_tool_allowed(ctx, "cancel_interview")
        adapter = resolve_tools_adapter(config)
        return adapter.cancel_interview(
            ctx,
            entretien_id=entretien_id,
            motif=motif,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("cancel_interview", _run)


@tool("save_interview_questions", args_schema=SaveInterviewQuestionsInput)
def save_interview_questions(
    entretien_id: int,
    questions: list[dict[str, Any]],
    config: RunnableConfig,
) -> dict[str, Any]:
    """Enregistre les questions de préparation brouillon d'un entretien."""

    def _run() -> dict[str, Any]:
        _assert_human_confirmation(config, "save_interview_questions")
        ctx = extract_user_context(config)
        assert_action_tool_allowed(ctx, "save_interview_questions")
        adapter = resolve_tools_adapter(config)
        return adapter.save_interview_questions(
            ctx,
            entretien_id=entretien_id,
            questions=questions,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("save_interview_questions", _run)


@tool("declare_unavailability", args_schema=DeclareUnavailabilityInput)
def declare_unavailability(
    date: str,
    motif: str,
    config: RunnableConfig,
    evaluateur_id: int | None = None,
    entretien_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Déclare une indisponibilité / désistement d'urgence après confirmation humaine."""

    def _run() -> dict[str, Any]:
        _assert_human_confirmation(config, "declare_unavailability")
        ctx = extract_user_context(config)
        assert_action_tool_allowed(ctx, "declare_unavailability")
        adapter = resolve_tools_adapter(config)
        return adapter.declare_unavailability(
            ctx,
            date=date,
            motif=motif,
            evaluateur_id=evaluateur_id,
            entretien_ids=entretien_ids,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("declare_unavailability", _run)


ACT_TOOLS_BY_NAME: dict[str, BaseTool] = {
    "transition_candidate": transition_candidate,
    "request_manager_opinion": request_manager_opinion,
    "propose_schedule": propose_schedule,
    "reschedule_interview": reschedule_interview,
    "cancel_interview": cancel_interview,
    "save_interview_questions": save_interview_questions,
    "declare_unavailability": declare_unavailability,
}

ACT_TOOL_SCHEMAS: dict[str, type[BaseModel]] = {
    "transition_candidate": TransitionCandidateInput,
    "request_manager_opinion": RequestManagerOpinionInput,
    "propose_schedule": ProposeScheduleInput,
    "reschedule_interview": RescheduleInterviewInput,
    "cancel_interview": CancelInterviewInput,
    "save_interview_questions": SaveInterviewQuestionsInput,
    "declare_unavailability": DeclareUnavailabilityInput,
}


def execute_confirmed_action(
    *,
    tool_name: str,
    parametres: dict[str, Any],
    context: AgentUserContext,
    session: Session | None = None,
    adapter: BackendToolsAdapter | None = None,
) -> dict[str, Any]:
    """Point d'entrée unique du moteur de confirmation pour exécuter un outil Type A.

    Revérifie RBAC + schéma Pydantic, injecte le marqueur de confirmation interne,
    et invoque l'outil correspondant.
    """
    assert_action_tool_allowed(context, tool_name)
    tool_obj = ACT_TOOLS_BY_NAME.get(tool_name)
    schema = ACT_TOOL_SCHEMAS.get(tool_name)
    if tool_obj is None or schema is None:
        raise ToolExecutionError(
            f"Outil d'action non enregistré : '{tool_name}'.",
            code="UNKNOWN_ACTION_TOOL",
        )

    validated = schema.model_validate(parametres)
    configurable: dict[str, Any] = {
        CONFIGURABLE_CONTEXT_KEY: context,
        _CONFIRMED_ACTION_KEY: _CONFIRMED_ACTION_MARKER,
    }
    if session is not None:
        configurable[CONFIGURABLE_SESSION_KEY] = session
    if adapter is not None:
        configurable[CONFIGURABLE_ADAPTER_KEY] = adapter

    return cast(
        dict[str, Any],
        tool_obj.invoke(
            validated.model_dump(mode="python"),
            config={"configurable": configurable},
        ),
    )
