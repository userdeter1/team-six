"""Contexte utilisateur et matrice de permissions du module assistant.

Principe directeur (« Le message reste une donnée » — architecture-agentique.md) :
- `AgentUserContext` est toujours dérivé du JWT vérifié, jamais du prompt ni d'un CV.
- Seuls les 5 rôles internes ont accès à l'assistant ; `candidat` est bloqué (403).
- Les permissions suivent la triple barrière : routeur (assistants autorisés),
  couche outils (liste blanche ROLE_TOOLS), et services/API backend.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Annotated, Any, Literal, cast

import jwt
from fastapi import Depends, Header, HTTPException, status
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, ConfigDict, Field

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.db import SessionDep
from recrutement_api.core.security import TOKEN_TYPE_ACCESS
from recrutement_api.modules.auth.service import list_active_users_by_ids

InternalRole = Literal[
    "manager",
    "drh",
    "recruteur",
    "evaluateur_interne",
    "evaluateur",
    "admin",
]

AssistantCode = Literal[
    "A0",
    "A1",
    "A2",
    "A3",
    "A4",
    "A5",
    "A6",
    "A7",
    "A8",
    "A9",
]

ToolMode = Literal["L", "A"]

INTERNAL_ROLES: frozenset[str] = frozenset(
    {"manager", "drh", "recruteur", "evaluateur_interne", "evaluateur", "admin"}
)
BLOCKED_ROLES: frozenset[str] = frozenset({"candidat"})

CONFIGURABLE_CONTEXT_KEY = "agent_user_context"
CONFIGURABLE_JWT_KEY = "jwt"


class AssistantPermissionError(Exception):
    """Erreur métier levée lorsqu'un rôle tente d'accéder à un assistant ou outil interdit."""

    def __init__(self, message: str, *, role: InternalRole, allowed_hint: str) -> None:
        super().__init__(message)
        self.message = message
        self.role = role
        self.allowed_hint = allowed_hint


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Spécification d'un outil du catalogue (architecture-agentique.md)."""

    name: str
    mode: ToolMode  # L = lecture directe, A = action (confirmation humaine obligatoire)
    assistants: frozenset[AssistantCode]
    allowed_roles: frozenset[InternalRole]
    requires_confirmation: bool = False
    description: str = ""


# Matrice rôle / assistant issue exactement d'architecture-agentique.md (§ Permissions).
ROLE_ASSISTANTS: dict[InternalRole, frozenset[AssistantCode]] = {
    "manager": frozenset({"A0", "A1", "A4", "A5", "A8"}),
    "drh": frozenset({"A0", "A1", "A2", "A3", "A4", "A5", "A8"}),
    "recruteur": frozenset({"A0", "A2", "A3", "A4", "A5", "A6", "A7", "A8"}),
    "evaluateur_interne": frozenset({"A0", "A4", "A6", "A7"}),
    "evaluateur": frozenset({"A0", "A4", "A6", "A9"}),
    "admin": frozenset({"A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9"}),
}

ROLE_CAPABILITIES_HINT: dict[InternalRole, str] = {
    "manager": (
        "Vous pouvez formuler ou préciser vos demandes de recrutement, consulter vos dossiers "
        "et émettre vos avis sur les candidatures et décisions finales."
    ),
    "drh": (
        "Vous pouvez examiner les demandes, valider les stratégies de diffusion, analyser les "
        "candidatures et synthèses d'évaluations, et consulter le journal d'audit."
    ),
    "recruteur": (
        "Vous pouvez rédiger vos offres, préparer la stratégie de diffusion, analyser les CV "
        "de vos campagnes, gérer la présélection et préparer la synthèse des entretiens."
    ),
    "evaluateur_interne": (
        "Vous pouvez planifier et reprogrammer des entretiens sans conflit, consulter les "
        "dossiers candidats à évaluer et affecter les évaluateurs compétents."
    ),
    "evaluateur": (
        "Vous pouvez préparer vos entretiens assignés, consulter les CV qui vous sont "
        "attribués, déclarer vos disponibilités ou signaler un empêchement."
    ),
    "admin": (
        "Vous pouvez piloter l'ensemble des recrutements : demandes, offres, candidatures, "
        "planification d'entretiens, analyse de CV, synthèses et suivi d'audit."
    ),
}

# Catalogue complet des outils (L = lecture, A = action) — architecture-agentique.md.
TOOL_CATALOG: dict[str, ToolSpec] = {
    # A1 — Grill-me de la demande
    "get_department_profile": ToolSpec(
        name="get_department_profile",
        mode="L",
        assistants=frozenset({"A1"}),
        allowed_roles=frozenset({"manager", "drh"}),
        description="Critères par défaut, langues et outils du département.",
    ),
    "search_job_profiles": ToolSpec(
        name="search_job_profiles",
        mode="L",
        assistants=frozenset({"A1"}),
        allowed_roles=frozenset({"manager", "drh"}),
        description="Recherche de fiches validées proches comme exemples.",
    ),
    "save_request_draft": ToolSpec(
        name="save_request_draft",
        mode="A",
        assistants=frozenset({"A1"}),
        allowed_roles=frozenset({"manager"}),
        requires_confirmation=False,
        description="Enregistre un brouillon privé de demande.",
    ),
    "submit_request": ToolSpec(
        name="submit_request",
        mode="A",
        assistants=frozenset({"A1"}),
        allowed_roles=frozenset({"manager"}),
        requires_confirmation=True,
        description="Soumet la demande v1 à la DRH après confirmation.",
    ),
    # A2 — Rédaction de l'offre
    "get_request_version": ToolSpec(
        name="get_request_version",
        mode="L",
        assistants=frozenset({"A2"}),
        allowed_roles=frozenset({"recruteur", "drh"}),
        description="Lit la version validée de la demande.",
    ),
    "get_offer_template": ToolSpec(
        name="get_offer_template",
        mode="L",
        assistants=frozenset({"A2"}),
        allowed_roles=frozenset({"recruteur", "drh"}),
        description="Lit le modèle d'offre du département et la charte Doxa.",
    ),
    "save_offer_draft": ToolSpec(
        name="save_offer_draft",
        mode="A",
        assistants=frozenset({"A2"}),
        allowed_roles=frozenset({"recruteur"}),
        requires_confirmation=True,
        description="Enregistre le brouillon d'offre lié à la version de demande.",
    ),
    # A3 — Agent de recherche des canaux
    "get_offer": ToolSpec(
        name="get_offer",
        mode="L",
        assistants=frozenset({"A3"}),
        allowed_roles=frozenset({"recruteur", "drh"}),
        description="Lit la version anonymisée de l'offre.",
    ),
    "count_internal_matches": ToolSpec(
        name="count_internal_matches",
        mode="L",
        assistants=frozenset({"A3"}),
        allowed_roles=frozenset({"recruteur", "drh"}),
        description="Compte les profils internes proches (extraits anonymisés).",
    ),
    "get_channel_history": ToolSpec(
        name="get_channel_history",
        mode="L",
        assistants=frozenset({"A3"}),
        allowed_roles=frozenset({"recruteur", "drh"}),
        description="Statistiques passées par canal chez Doxa.",
    ),
    "suggest_cabinets": ToolSpec(
        name="suggest_cabinets",
        mode="L",
        assistants=frozenset({"A3"}),
        allowed_roles=frozenset({"recruteur", "drh"}),
        description="Recherche les cabinets spécialisés par spécialité et wilaya.",
    ),
    "web_search": ToolSpec(
        name="web_search",
        mode="L",
        assistants=frozenset({"A3"}),
        allowed_roles=frozenset({"recruteur"}),
        description="Recherche web externe en lecture seule sur offre anonymisée.",
    ),
    "read_page": ToolSpec(
        name="read_page",
        mode="L",
        assistants=frozenset({"A3"}),
        allowed_roles=frozenset({"recruteur"}),
        description="Lecture sécurisée d'une page HTTPS publique (sans adresses privées).",
    ),
    "save_strategy": ToolSpec(
        name="save_strategy",
        mode="A",
        assistants=frozenset({"A3"}),
        allowed_roles=frozenset({"recruteur"}),
        requires_confirmation=True,
        description="Enregistre la stratégie de diffusion proposée après confirmation.",
    ),
    # A4 / A5 / A9 — Recherche documentaire & présélection
    "search_documents": ToolSpec(
        name="search_documents",
        mode="L",
        assistants=frozenset({"A1", "A4", "A5", "A9"}),
        allowed_roles=frozenset(
            {"manager", "drh", "recruteur", "evaluateur_interne", "evaluateur"}
        ),
        description="Recherche hybride pgvector + plein texte pré-filtrée par droits.",
    ),
    "ask_jev": ToolSpec(
        name="ask_jev",
        mode="L",
        assistants=frozenset({"A5"}),
        allowed_roles=frozenset({"recruteur"}),
        description="Interroge le service interne Open-Jev pour les probabilités par critère.",
    ),
    "get_criteria": ToolSpec(
        name="get_criteria",
        mode="L",
        assistants=frozenset({"A5", "A7"}),
        allowed_roles=frozenset({"recruteur", "evaluateur_interne", "drh"}),
        description="Lit les critères pondérés de la version active de l'offre.",
    ),
    "list_candidates": ToolSpec(
        name="list_candidates",
        mode="L",
        assistants=frozenset({"A4", "A5", "A6", "A7"}),
        allowed_roles=frozenset({"drh", "recruteur", "evaluateur_interne"}),
        description="Liste paginée des candidatures d'une offre.",
    ),
    # A6 — Actions en langage naturel (toujours confirmées)
    "transition_candidate": ToolSpec(
        name="transition_candidate",
        mode="A",
        assistants=frozenset({"A5", "A6"}),
        allowed_roles=frozenset({"recruteur"}),
        requires_confirmation=True,
        description="Change le statut d'une candidature avec motif obligatoire si écartée.",
    ),
    "request_manager_opinion": ToolSpec(
        name="request_manager_opinion",
        mode="A",
        assistants=frozenset({"A6"}),
        allowed_roles=frozenset({"recruteur"}),
        requires_confirmation=True,
        description="Sollicite l'avis du manager sur une ou plusieurs candidatures.",
    ),
    # A7 — Organisateur d'entretiens
    "get_skills_to_assess": ToolSpec(
        name="get_skills_to_assess",
        mode="L",
        assistants=frozenset({"A7"}),
        allowed_roles=frozenset({"evaluateur_interne", "recruteur"}),
        description="Lit les critères évaluables en entretien pour une offre.",
    ),
    "find_evaluators": ToolSpec(
        name="find_evaluators",
        mode="L",
        assistants=frozenset({"A7"}),
        allowed_roles=frozenset({"evaluateur_interne", "recruteur"}),
        description="Recherche les évaluateurs compétents (niveau >= 4) en excluant les absents.",
    ),
    "get_availability": ToolSpec(
        name="get_availability",
        mode="L",
        assistants=frozenset({"A6", "A7"}),
        allowed_roles=frozenset({"evaluateur_interne", "evaluateur", "recruteur"}),
        description="Lit les plages libres déclarées sur une période.",
    ),
    "get_candidate_constraints": ToolSpec(
        name="get_candidate_constraints",
        mode="L",
        assistants=frozenset({"A7"}),
        allowed_roles=frozenset({"evaluateur_interne"}),
        description="Lit les préférences et contraintes de créneau d'un candidat.",
    ),
    "draft_schedule": ToolSpec(
        name="draft_schedule",
        mode="L",
        assistants=frozenset({"A7"}),
        allowed_roles=frozenset({"evaluateur_interne"}),
        description="Solveur déterministe en code produisant un planning sans chevauchement.",
    ),
    "propose_schedule": ToolSpec(
        name="propose_schedule",
        mode="A",
        assistants=frozenset({"A7"}),
        allowed_roles=frozenset({"evaluateur_interne"}),
        requires_confirmation=True,
        description="Crée les entretiens proposés et envoie les notifications après validation.",
    ),
    "list_interviews": ToolSpec(
        name="list_interviews",
        mode="L",
        assistants=frozenset({"A6", "A7"}),
        allowed_roles=frozenset({"evaluateur_interne", "evaluateur", "recruteur"}),
        description="Liste les entretiens filtrés par évaluateur, date ou offre.",
    ),
    "reschedule_interview": ToolSpec(
        name="reschedule_interview",
        mode="A",
        assistants=frozenset({"A6", "A7"}),
        allowed_roles=frozenset({"evaluateur_interne"}),
        requires_confirmation=True,
        description="Reprogramme un entretien et notifie candidat et évaluateurs.",
    ),
    "cancel_interview": ToolSpec(
        name="cancel_interview",
        mode="A",
        assistants=frozenset({"A6", "A7"}),
        allowed_roles=frozenset({"evaluateur_interne"}),
        requires_confirmation=True,
        description="Annule un entretien avec motif obligatoire et notification immédiate.",
    ),
    "declare_unavailability": ToolSpec(
        name="declare_unavailability",
        mode="A",
        assistants=frozenset({"A6"}),
        allowed_roles=frozenset({"evaluateur", "evaluateur_interne"}),
        requires_confirmation=True,
        description="Déclare une indisponibilité ou un désistement sur une plage donnée.",
    ),
    "save_interview_questions": ToolSpec(
        name="save_interview_questions",
        mode="A",
        assistants=frozenset({"A7", "A9"}),
        allowed_roles=frozenset({"evaluateur_interne", "evaluateur"}),
        requires_confirmation=False,
        description="Enregistre les questions suggérées dans la fiche de préparation.",
    ),
    # A8 — Synthèse
    "get_evaluations": ToolSpec(
        name="get_evaluations",
        mode="L",
        assistants=frozenset({"A8"}),
        allowed_roles=frozenset({"recruteur", "drh", "manager"}),
        description="Lit les grilles d'évaluation soumises, tests et avis manager.",
    ),
    # A9 — Copilote évaluateur
    "get_my_interview": ToolSpec(
        name="get_my_interview",
        mode="L",
        assistants=frozenset({"A9"}),
        allowed_roles=frozenset({"evaluateur"}),
        description="Lit un entretien assigné à l'évaluateur connecté (fenêtre active).",
    ),
    "save_evaluation_draft": ToolSpec(
        name="save_evaluation_draft",
        mode="A",
        assistants=frozenset({"A9"}),
        allowed_roles=frozenset({"evaluateur"}),
        requires_confirmation=False,
        description="Enregistre un brouillon privé d'observations (jamais de note IA).",
    ),
}

ROLE_TOOLS: dict[InternalRole, frozenset[str]] = {
    role: (
        frozenset(TOOL_CATALOG.keys())
        if role == "admin"
        else frozenset(name for name, spec in TOOL_CATALOG.items() if role in spec.allowed_roles)
    )
    for role in ROLE_ASSISTANTS
}

ASSISTANT_TOOLS: dict[AssistantCode, frozenset[str]] = {
    code: frozenset(name for name, spec in TOOL_CATALOG.items() if code in spec.assistants)
    for code in ("A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9")
}


def is_action_tool(tool_name: str) -> bool:
    """Indique si un outil du catalogue est un outil d'action (Type A)."""
    spec = TOOL_CATALOG.get(tool_name)
    return spec is not None and spec.mode == "A"


class AgentUserContext(BaseModel):
    """Contexte immuable dérivé uniquement du JWT et injecté via LangGraph `configurable`."""

    model_config = ConfigDict(frozen=True)

    user_id: int = Field(gt=0)
    role: InternalRole
    department_id: int | None = None
    email: str | None = None
    jwt_or_session: str = Field(repr=False, exclude=True)

    def allowed_assistants(self) -> frozenset[AssistantCode]:
        return ROLE_ASSISTANTS[self.role]

    def allowed_tools(self) -> frozenset[str]:
        return ROLE_TOOLS[self.role]

    def can_use_assistant(self, assistant: AssistantCode) -> bool:
        return assistant in ROLE_ASSISTANTS[self.role]

    def can_use_tool(self, tool_name: str, *, assistant: AssistantCode | None = None) -> bool:
        spec = TOOL_CATALOG.get(tool_name)
        if spec is None:
            return False
        if self.role != "admin" and self.role not in spec.allowed_roles:
            return False
        return assistant is None or assistant in spec.assistants

    def assert_assistant_allowed(self, assistant: AssistantCode) -> None:
        if not self.can_use_assistant(assistant):
            raise AssistantPermissionError(
                f"L'assistant {assistant} n'est pas autorisé pour le rôle '{self.role}'.",
                role=self.role,
                allowed_hint=ROLE_CAPABILITIES_HINT[self.role],
            )

    def assert_tool_allowed(
        self, tool_name: str, *, assistant: AssistantCode | None = None
    ) -> ToolSpec:
        spec = TOOL_CATALOG.get(tool_name)
        if spec is None:
            raise AssistantPermissionError(
                f"Outil inconnu ou hors liste blanche : '{tool_name}'.",
                role=self.role,
                allowed_hint=ROLE_CAPABILITIES_HINT[self.role],
            )
        if not self.can_use_tool(tool_name, assistant=assistant):
            raise AssistantPermissionError(
                f"L'outil '{tool_name}' n'est pas autorisé pour le rôle '{self.role}'.",
                role=self.role,
                allowed_hint=ROLE_CAPABILITIES_HINT[self.role],
            )
        return spec

    def to_langgraph_configurable(self, thread_id: str, **extra: Any) -> dict[str, Any]:
        """Construit la section `configurable` injectée dans un graphe LangGraph."""
        configurable: dict[str, Any] = {
            "thread_id": thread_id,
            CONFIGURABLE_CONTEXT_KEY: self,
            CONFIGURABLE_JWT_KEY: self.jwt_or_session,
        }
        configurable.update(extra)
        return configurable

    def safe_summary(self) -> dict[str, Any]:
        """Résumé journalisable sans jamais inclure le jeton JWT."""
        return {
            "user_id": self.user_id,
            "role": self.role,
            "department_id": self.department_id,
        }


def extract_user_context(config: RunnableConfig) -> AgentUserContext:
    """Récupère et valide `AgentUserContext` depuis `config['configurable']`."""
    configurable = config.get("configurable")
    if not isinstance(configurable, dict):
        raise ValueError("Configuration LangGraph invalide : bloc 'configurable' manquant.")
    ctx = configurable.get(CONFIGURABLE_CONTEXT_KEY)
    if not isinstance(ctx, AgentUserContext):
        raise ValueError(
            "AgentUserContext manquant dans config['configurable'] : "
            "le contexte doit être injecté depuis le JWT."
        )
    return ctx


def resolve_jwt_secret(settings: Settings | None = None) -> str:
    """Retourne la clé de signature JWT (refuse un secret vide en production)."""
    active_settings = settings or get_settings()
    if active_settings.jwt_secret:
        return active_settings.jwt_secret
    if active_settings.is_production:
        raise RuntimeError("JWT_SECRET doit être configurée en production.")
    return hashlib.sha256(f"doxa-local:{active_settings.app_env}".encode()).hexdigest()


def decode_user_context_from_jwt(token: str, settings: Settings | None = None) -> AgentUserContext:
    """Vérifie le JWT signé et construit `AgentUserContext`.

    - 401 si le jeton est absent, expiré ou invalide.
    - 403 si le rôle est `candidat` ou hors des 5 rôles internes autorisés.
    """
    active_settings = settings or get_settings()
    signing_key = resolve_jwt_secret(active_settings)
    try:
        payload = jwt.decode(
            token,
            signing_key,
            algorithms=[active_settings.jwt_algorithm],
            options={"require": ["sub", "role"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Jeton d'authentification expiré.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Jeton d'authentification invalide.",
        ) from exc

    raw_token_type = payload.get("type")
    if raw_token_type is not None and raw_token_type != TOKEN_TYPE_ACCESS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Type de jeton d'authentification invalide.",
        )

    raw_role = str(payload.get("role", "")).strip().lower()
    if raw_role in BLOCKED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="L'assistant IA n'est pas accessible depuis l'espace candidat.",
        )
    if raw_role not in INTERNAL_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Votre rôle ne permet pas d'accéder à l'assistant IA.",
        )

    raw_sub = payload.get("sub")
    if raw_sub is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Identifiant utilisateur manquant dans le jeton.",
        )
    try:
        user_id = int(raw_sub)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Identifiant utilisateur invalide dans le jeton.",
        ) from exc
    if user_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Identifiant utilisateur invalide dans le jeton.",
        )

    raw_dept = payload.get("department_id")
    department_id: int | None = None
    if raw_dept is not None:
        try:
            department_id = int(raw_dept)
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Département invalide dans le jeton.",
            ) from exc

    email = payload.get("email")
    return AgentUserContext(
        user_id=user_id,
        role=cast(InternalRole, raw_role),
        department_id=department_id,
        email=str(email) if email is not None else None,
        jwt_or_session=token,
    )


def get_agent_user_context(
    session: SessionDep,
    authorization: Annotated[str | None, Header()] = None,
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> AgentUserContext:
    """Dépendance FastAPI extrayant `AgentUserContext` depuis l'en-tête Bearer JWT.

    Lorsque le JWT provient de `POST /api/auth/login` (BE-01) et n'embarque que `sub`/`role`,
    complète `department_id` et `email` via le service public `auth.service` sans jamais
    importer `auth.models`.
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentification requise (en-tête Authorization: Bearer <token>).",
        )
    token = authorization[7:].strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Jeton Bearer vide.",
        )
    context = decode_user_context_from_jwt(token, settings=settings)
    if context.department_id is None or context.email is None:
        users = list_active_users_by_ids(session, [context.user_id])
        if users and users[0].role.value == context.role:
            matched = users[0]
            return AgentUserContext(
                user_id=context.user_id,
                role=context.role,
                department_id=(
                    context.department_id
                    if context.department_id is not None
                    else matched.department_id
                ),
                email=context.email if context.email is not None else matched.email,
                jwt_or_session=context.jwt_or_session,
            )
    return context


AgentUserContextDep = Annotated[AgentUserContext, Depends(get_agent_user_context)]
