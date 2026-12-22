"""Registre centralisé des outils IA et garde-fous RBAC (`ROLE_TOOLS[role]`).

Principes d'architecture (`architecture-agentique.md` § Catalogue des outils & § Permissions) :
1. Liste blanche stricte par rôle (`ROLE_TOOLS[role]`) : tout outil hors liste est refusé.
2. Séparation stricte Type L (Lecture) vs Type A (Action) :
   - `get_read_tools_for_role(...)` ne retourne JAMAIS d'outil de `act_tools.py`.
   - Aucun outil Type A ne peut être lié à une boucle LLM libre sans passer par
     `action_en_attente` + confirmation humaine (`interrupt()`).
3. Erreurs toujours structurées et lisibles : aucune stacktrace brute n'est renvoyée au LLM.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException
from langchain_core.tools import BaseTool
from pydantic import BaseModel, ValidationError

from recrutement_api.modules.assistant.context import (
    ASSISTANT_TOOLS,
    ROLE_CAPABILITIES_HINT,
    ROLE_TOOLS,
    TOOL_CATALOG,
    AgentUserContext,
    AssistantCode,
    AssistantPermissionError,
    InternalRole,
    ToolMode,
    ToolSpec,
    is_action_tool,
)

__all__ = [
    "ASSISTANT_TOOLS",
    "ROLE_TOOLS",
    "TOOL_CATALOG",
    "ToolExecutionError",
    "ToolSpec",
    "assert_action_tool_allowed",
    "assert_tool_in_role_allowlist",
    "get_act_tool_schema",
    "get_read_tools_for_role",
    "is_action_tool",
    "safe_execute_tool",
    "tool_error",
    "tool_ok",
]


class ToolExecutionError(Exception):
    """Erreur métier structurée levée lors de l'exécution d'un outil."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "TOOL_EXECUTION_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}


def tool_ok(tool_name: str, data: dict[str, Any]) -> dict[str, Any]:
    """Enveloppe standard d'un retour d'outil réussi."""
    return {
        "ok": True,
        "tool": tool_name,
        "data": data,
    }


def tool_error(
    tool_name: str,
    *,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Enveloppe standard d'une erreur d'outil lisible (jamais de stacktrace brute)."""
    payload: dict[str, Any] = {
        "ok": False,
        "tool": tool_name,
        "error": {
            "code": code,
            "message": message,
        },
    }
    if details:
        payload["error"]["details"] = details
    return payload


def assert_tool_in_role_allowlist(
    context: AgentUserContext,
    tool_name: str,
    *,
    expected_mode: ToolMode | None = None,
    assistant: AssistantCode | None = None,
) -> ToolSpec:
    """Vérifie qu'un outil appartient à `ROLE_TOOLS[context.role]` et au mode attendu (L/A)."""
    allowed_for_role = ROLE_TOOLS.get(context.role, frozenset())
    if tool_name not in allowed_for_role:
        raise AssistantPermissionError(
            f"L'outil '{tool_name}' n'est pas autorisé pour le rôle '{context.role}'.",
            role=context.role,
            allowed_hint=ROLE_CAPABILITIES_HINT[context.role],
        )

    spec = context.assert_tool_allowed(tool_name, assistant=assistant)
    if expected_mode is not None and spec.mode != expected_mode:
        raise AssistantPermissionError(
            f"L'outil '{tool_name}' est de type '{spec.mode}' (attendu : '{expected_mode}').",
            role=context.role,
            allowed_hint=ROLE_CAPABILITIES_HINT[context.role],
        )
    return spec


def assert_action_tool_allowed(
    context: AgentUserContext,
    tool_name: str,
    *,
    assistant: AssistantCode | None = None,
) -> ToolSpec:
    """Vérifie qu'un outil est bien un outil d'action (Type A) autorisé pour ce rôle."""
    return assert_tool_in_role_allowlist(
        context,
        tool_name,
        expected_mode="A",
        assistant=assistant,
    )


def get_read_tools_for_role(
    role: InternalRole,
    *,
    assistant: AssistantCode | None = None,
) -> list[BaseTool]:
    """Retourne uniquement les outils de Lecture (Type L) autorisés pour `role`.

    Garantie de sécurité : aucun outil de `act_tools.py` (Type A) n'est jamais retourné ici.
    """
    from recrutement_api.modules.assistant.tools.read_tools import READ_TOOLS_BY_NAME

    allowed_names = ROLE_TOOLS.get(role, frozenset())
    if assistant is not None:
        allowed_names = allowed_names & ASSISTANT_TOOLS.get(assistant, frozenset())

    tools: list[BaseTool] = []
    for name in sorted(allowed_names):
        spec = TOOL_CATALOG.get(name)
        if spec is None or spec.mode != "L":
            continue
        tool_obj = READ_TOOLS_BY_NAME.get(name)
        if tool_obj is not None:
            tools.append(tool_obj)
    return tools


def get_act_tool_schema(tool_name: str) -> type[BaseModel]:
    """Retourne le schéma Pydantic de validation d'un outil d'action (Type A)."""
    from recrutement_api.modules.assistant.tools.act_tools import ACT_TOOL_SCHEMAS

    schema = ACT_TOOL_SCHEMAS.get(tool_name)
    if schema is None:
        raise ToolExecutionError(
            f"Outil d'action inconnu ou non enregistré : '{tool_name}'.",
            code="UNKNOWN_ACTION_TOOL",
        )
    return schema


def safe_execute_tool(
    tool_name: str,
    fn: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Exécute un outil et convertit toute exception en erreur structurée lisible.

    Garantit qu'aucune stacktrace Python brute ne remonte jamais au LLM.
    """
    try:
        data = fn()
        return tool_ok(tool_name, data)
    except AssistantPermissionError as exc:
        return tool_error(
            tool_name,
            code="FORBIDDEN",
            message=exc.message,
            details={"role": exc.role, "allowed_hint": exc.allowed_hint},
        )
    except ValidationError as exc:
        return tool_error(
            tool_name,
            code="VALIDATION_ERROR",
            message="Paramètres invalides pour cet outil.",
            details={
                "errors": [
                    {
                        "field": ".".join(str(part) for part in err.get("loc", ())),
                        "reason": err.get("msg", "valeur invalide"),
                    }
                    for err in exc.errors()
                ]
            },
        )
    except ToolExecutionError as exc:
        return tool_error(
            tool_name,
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else "Erreur métier backend."
        return tool_error(
            tool_name,
            code=f"HTTP_{exc.status_code}",
            message=detail,
        )
    except ValueError as exc:
        return tool_error(
            tool_name,
            code="INVALID_ARGUMENT",
            message=str(exc) or "Paramètre invalide.",
        )
    except Exception:
        return tool_error(
            tool_name,
            code="INTERNAL_TOOL_ERROR",
            message=(
                f"L'outil '{tool_name}' a rencontré une erreur interne temporaire. "
                "Veuillez réessayer ou contacter un administrateur."
            ),
        )
