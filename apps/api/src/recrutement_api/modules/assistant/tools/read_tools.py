"""Outils LangChain de Lecture (Type L) — exécution directe après contrôle RBAC.

Chaque outil :
- Valide ses paramètres via un schéma Pydantic strict (`extra="forbid"`).
- Extrait `AgentUserContext` uniquement depuis `config["configurable"]` (jamais du prompt).
- Vérifie la liste blanche `ROLE_TOOLS[context.role]` et le mode `L`.
- Retourne toujours une enveloppe JSON structurée (jamais de stacktrace brute).
"""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field

from recrutement_api.modules.assistant.context import extract_user_context
from recrutement_api.modules.assistant.tools.adapters import (
    resolve_db_session,
    resolve_tools_adapter,
)
from recrutement_api.modules.assistant.tools.registry import (
    assert_tool_in_role_allowlist,
    safe_execute_tool,
)

# ---------------------------------------------------------------------------
# Schémas Pydantic de validation des paramètres (Type L)
# ---------------------------------------------------------------------------


class GetCriteriaInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offre_id: int = Field(gt=0, description="Identifiant de l'offre.")


class GetSkillsToAssessInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offre_id: int = Field(gt=0, description="Identifiant de l'offre.")


class ListCandidatesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offre_id: int = Field(gt=0, description="Identifiant de l'offre.")
    statut: str | None = Field(
        default=None, max_length=64, description="Filtre optionnel de statut."
    )
    page: int = Field(default=1, ge=1, le=1000, description="Numéro de page (1..1000).")


class FindEvaluatorsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    competence_ids: list[int] = Field(
        min_length=1,
        max_length=50,
        description="Identifiants des compétences à couvrir.",
    )
    exclure: list[int] | None = Field(
        default=None,
        max_length=100,
        description="Identifiants utilisateurs à exclure (absents, conflits).",
    )


class GetAvailabilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_ids: list[int] = Field(
        min_length=1,
        max_length=50,
        description="Identifiants des utilisateurs dont lire les disponibilités.",
    )
    periode: str = Field(
        min_length=2,
        max_length=120,
        description="Période cible (ex. '2026-12-22/2026-12-26').",
    )


class GetCandidateConstraintsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidature_id: int = Field(gt=0, description="Identifiant de la candidature.")


class ListInterviewsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evaluateur_id: int | None = Field(default=None, gt=0, description="Filtre évaluateur.")
    date: str | None = Field(default=None, max_length=32, description="Date cible (YYYY-MM-DD).")
    offre_id: int | None = Field(default=None, gt=0, description="Filtre offre.")


class GetMyInterviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entretien_id: int = Field(gt=0, description="Identifiant de l'entretien assigné.")


class SearchDocumentsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requete: str = Field(min_length=1, max_length=1000, description="Requête documentaire.")
    filtres: dict[str, Any] | None = Field(
        default=None,
        description="Filtres structurés optionnels (secteur, outil, durée minimale...).",
    )
    offre_id: int | None = Field(default=None, gt=0, description="Filtre optionnel par offre.")
    candidature_id: int | None = Field(
        default=None, gt=0, description="Filtre optionnel par candidature."
    )


class GetEvaluationsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offre_id: int = Field(gt=0, description="Identifiant de l'offre.")


# ---------------------------------------------------------------------------
# Outils @tool (Type L — Lecture seule)
# ---------------------------------------------------------------------------


@tool("get_criteria", args_schema=GetCriteriaInput)
def get_criteria(offre_id: int, config: RunnableConfig) -> dict[str, Any]:
    """Lit les critères pondérés de la version active d'une offre."""

    def _run() -> dict[str, Any]:
        ctx = extract_user_context(config)
        assert_tool_in_role_allowlist(ctx, "get_criteria", expected_mode="L")
        adapter = resolve_tools_adapter(config)
        return adapter.get_criteria(ctx, offre_id=offre_id, session=resolve_db_session(config))

    return safe_execute_tool("get_criteria", _run)


@tool("get_skills_to_assess", args_schema=GetSkillsToAssessInput)
def get_skills_to_assess(offre_id: int, config: RunnableConfig) -> dict[str, Any]:
    """Lit les critères évaluables en entretien pour une offre."""

    def _run() -> dict[str, Any]:
        ctx = extract_user_context(config)
        assert_tool_in_role_allowlist(ctx, "get_skills_to_assess", expected_mode="L")
        adapter = resolve_tools_adapter(config)
        return adapter.get_skills_to_assess(
            ctx, offre_id=offre_id, session=resolve_db_session(config)
        )

    return safe_execute_tool("get_skills_to_assess", _run)


@tool("list_candidates", args_schema=ListCandidatesInput)
def list_candidates(
    offre_id: int,
    config: RunnableConfig,
    statut: str | None = None,
    page: int = 1,
) -> dict[str, Any]:
    """Liste paginée des candidatures d'une offre."""

    def _run() -> dict[str, Any]:
        ctx = extract_user_context(config)
        assert_tool_in_role_allowlist(ctx, "list_candidates", expected_mode="L")
        adapter = resolve_tools_adapter(config)
        return adapter.list_candidates(
            ctx,
            offre_id=offre_id,
            statut=statut,
            page=page,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("list_candidates", _run)


@tool("find_evaluators", args_schema=FindEvaluatorsInput)
def find_evaluators(
    competence_ids: list[int],
    config: RunnableConfig,
    exclure: list[int] | None = None,
) -> dict[str, Any]:
    """Recherche les évaluateurs compétents en excluant les absents ou indisponibles."""

    def _run() -> dict[str, Any]:
        ctx = extract_user_context(config)
        assert_tool_in_role_allowlist(ctx, "find_evaluators", expected_mode="L")
        adapter = resolve_tools_adapter(config)
        return adapter.find_evaluators(
            ctx,
            competence_ids=competence_ids,
            exclure=exclure,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("find_evaluators", _run)


@tool("get_availability", args_schema=GetAvailabilityInput)
def get_availability(
    user_ids: list[int],
    periode: str,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Lit les plages libres déclarées pour une liste d'utilisateurs sur une période."""

    def _run() -> dict[str, Any]:
        ctx = extract_user_context(config)
        assert_tool_in_role_allowlist(ctx, "get_availability", expected_mode="L")
        adapter = resolve_tools_adapter(config)
        return adapter.get_availability(
            ctx,
            user_ids=user_ids,
            periode=periode,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("get_availability", _run)


@tool("get_candidate_constraints", args_schema=GetCandidateConstraintsInput)
def get_candidate_constraints(candidature_id: int, config: RunnableConfig) -> dict[str, Any]:
    """Lit les préférences et contraintes de créneau d'un candidat."""

    def _run() -> dict[str, Any]:
        ctx = extract_user_context(config)
        assert_tool_in_role_allowlist(ctx, "get_candidate_constraints", expected_mode="L")
        adapter = resolve_tools_adapter(config)
        return adapter.get_candidate_constraints(
            ctx, candidature_id=candidature_id, session=resolve_db_session(config)
        )

    return safe_execute_tool("get_candidate_constraints", _run)


@tool("list_interviews", args_schema=ListInterviewsInput)
def list_interviews(
    config: RunnableConfig,
    evaluateur_id: int | None = None,
    date: str | None = None,
    offre_id: int | None = None,
) -> dict[str, Any]:
    """Liste les entretiens filtrés par évaluateur, date ou offre."""

    def _run() -> dict[str, Any]:
        ctx = extract_user_context(config)
        assert_tool_in_role_allowlist(ctx, "list_interviews", expected_mode="L")
        adapter = resolve_tools_adapter(config)
        return adapter.list_interviews(
            ctx,
            evaluateur_id=evaluateur_id,
            date=date,
            offre_id=offre_id,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("list_interviews", _run)


@tool("get_my_interview", args_schema=GetMyInterviewInput)
def get_my_interview(entretien_id: int, config: RunnableConfig) -> dict[str, Any]:
    """Lit un entretien assigné à l'évaluateur connecté (fenêtre active)."""

    def _run() -> dict[str, Any]:
        ctx = extract_user_context(config)
        assert_tool_in_role_allowlist(ctx, "get_my_interview", expected_mode="L")
        adapter = resolve_tools_adapter(config)
        return adapter.get_my_interview(
            ctx, entretien_id=entretien_id, session=resolve_db_session(config)
        )

    return safe_execute_tool("get_my_interview", _run)


@tool("search_documents", args_schema=SearchDocumentsInput)
def search_documents(
    requete: str,
    config: RunnableConfig,
    filtres: dict[str, Any] | None = None,
    offre_id: int | None = None,
    candidature_id: int | None = None,
) -> dict[str, Any]:
    """Recherche hybride documentaire pré-filtrée par les droits de l'utilisateur."""

    def _run() -> dict[str, Any]:
        ctx = extract_user_context(config)
        assert_tool_in_role_allowlist(ctx, "search_documents", expected_mode="L")
        adapter = resolve_tools_adapter(config)
        return adapter.search_documents(
            ctx,
            requete=requete,
            filtres=filtres,
            offre_id=offre_id,
            candidature_id=candidature_id,
            session=resolve_db_session(config),
        )

    return safe_execute_tool("search_documents", _run)


@tool("get_evaluations", args_schema=GetEvaluationsInput)
def get_evaluations(offre_id: int, config: RunnableConfig) -> dict[str, Any]:
    """Lit les grilles d'évaluation soumises, tests et avis manager d'une offre."""

    def _run() -> dict[str, Any]:
        ctx = extract_user_context(config)
        assert_tool_in_role_allowlist(ctx, "get_evaluations", expected_mode="L")
        adapter = resolve_tools_adapter(config)
        return adapter.get_evaluations(ctx, offre_id=offre_id, session=resolve_db_session(config))

    return safe_execute_tool("get_evaluations", _run)


READ_TOOLS_BY_NAME: dict[str, BaseTool] = {
    "get_criteria": get_criteria,
    "get_skills_to_assess": get_skills_to_assess,
    "list_candidates": list_candidates,
    "find_evaluators": find_evaluators,
    "get_availability": get_availability,
    "get_candidate_constraints": get_candidate_constraints,
    "list_interviews": list_interviews,
    "get_my_interview": get_my_interview,
    "search_documents": search_documents,
    "get_evaluations": get_evaluations,
}
