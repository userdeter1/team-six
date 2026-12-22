"""Contrats Pydantic du module assistant : API Chat-Centric, 7 ui_blocks[] et open_panel.

Ce fichier fige le contrat entre le Backend Agentique (AI-01) et le JSON Renderer Frontend
(FE-08 #19). La liste des 7 blocs UI est fermée (`discriminator="type"`) : aucun HTML brut ni
code exécutable ne provient du LLM.
"""

from __future__ import annotations

from datetime import datetime
from ipaddress import ip_address
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

from recrutement_api.modules.assistant.context import AssistantCode

# ---------------------------------------------------------------------------
# Statuts ETIC & directives d'ouverture de panneau latéral droit (open_panel)
# ---------------------------------------------------------------------------

AssistantStatus = Literal[
    "OK",
    "AWAITING_APPROVAL",
    "CLARIFICATION_REQUIRED",
    "NOT_FOUND",
    "MISSING_PARAMETER",
    "FORBIDDEN",
    "ESCALATED",
    "ERROR",
]

OpenPanelId = Literal[
    "document_viewer",
    "demande_form",
    "demandes_list",
    "offre_detail",
    "strategie_diffusion",
    "candidatures_kanban",
    "planning_entretiens",
    "evaluation_grille",
    "synthese_decision",
    "audit_timeline",
]

PanelParamValue = str | int | float | bool | list[int] | list[str] | None


class OpenPanelDirective(BaseModel):
    """Directive typée pour ouvrir un tiroir/panneau latéral droit depuis le chat."""

    model_config = ConfigDict(extra="forbid")

    panel_id: OpenPanelId
    params: dict[str, PanelParamValue] = Field(default_factory=dict)
    title: str | None = Field(default=None, max_length=160)


# ---------------------------------------------------------------------------
# Journal d'exécution local (exposé dans run_log et run_log_drawer)
# ---------------------------------------------------------------------------


class RunLogEntry(BaseModel):
    """Étape individuelle enregistrée dans `ai_run_logs`."""

    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    run_id: str
    assistant: AssistantCode
    node: str
    tool_name: str | None = None
    input_summary: dict[str, Any] | None = None
    output_summary: dict[str, Any] | None = None
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=0, ge=0)
    status: str = "OK"
    error_message: str | None = None
    created_at: datetime | None = None


# ---------------------------------------------------------------------------
# 1. rag_results_card — Résultats RAG sourcés + mentions faibles écartées
# ---------------------------------------------------------------------------


class RagCitation(BaseModel):
    """Citation vérifiée reliant un extrait exact au document et passage source."""

    model_config = ConfigDict(extra="forbid")

    document_id: int = Field(gt=0)
    chunk_id: int | None = Field(default=None, gt=0)
    filename: str = Field(min_length=1, max_length=255)
    page: int | None = Field(default=None, ge=1)
    section: str | None = Field(default=None, max_length=120)
    excerpt: str = Field(min_length=1, max_length=1500)
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    open_panel: OpenPanelDirective | None = None


class RagCandidateMatch(BaseModel):
    """Candidat retenu dans une réponse RAG avec ses preuves citées."""

    model_config = ConfigDict(extra="forbid")

    candidature_id: int = Field(gt=0)
    candidate_label: str = Field(min_length=1, max_length=160)
    summary: str = Field(min_length=1, max_length=1000)
    experience_type: Literal["experience_pro", "projet", "formation", "autre"] = "experience_pro"
    citations: list[RagCitation] = Field(min_length=1)


class RagWeakMention(BaseModel):
    """Profil écarté explicitement (ex. formation courte Power BI de 2 jours sans projet réel)."""

    model_config = ConfigDict(extra="forbid")

    candidature_id: int = Field(gt=0)
    candidate_label: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=400)
    citation: RagCitation | None = None


class RagResultsCardProps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=1000)
    offre_id: int | None = Field(default=None, gt=0)
    candidates: list[RagCandidateMatch] = Field(default_factory=list)
    weak_mentions_excluded: list[RagWeakMention] = Field(default_factory=list)
    uncovered_points: list[str] = Field(default_factory=list)


class RagResultsCardBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["rag_results_card"] = "rag_results_card"
    props: RagResultsCardProps


# ---------------------------------------------------------------------------
# 2. approval_card — Porte humaine interrupt() (usage unique, expiration 15m)
# ---------------------------------------------------------------------------


class ApprovalCardProps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: str = Field(min_length=1, max_length=128)
    action_type: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=1000)
    effects: list[str] = Field(default_factory=list)
    notified_recipients: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    status: Literal["EN_ATTENTE", "CONFIRMEE", "ANNULEE", "EXPIREE"] = "EN_ATTENTE"
    expires_at: datetime | None = None
    confirm_label: str = Field(default="Confirmer", max_length=60)
    reject_label: str = Field(default="Refuser", max_length=60)


class ApprovalCardBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["approval_card"] = "approval_card"
    props: ApprovalCardProps


# ---------------------------------------------------------------------------
# 3. schedule_table_card — Planning proposé par A7 & plages proposées (2 à 4)
# ---------------------------------------------------------------------------


class ProposedSlot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_at: datetime
    end_at: datetime
    modalite: Literal["presentiel", "visio"] = "visio"
    location_or_link: str | None = Field(default=None, max_length=300)
    conflict_warning: str | None = Field(default=None, max_length=300)


class ScheduleEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidature_id: int = Field(gt=0)
    candidate_label: str = Field(min_length=1, max_length=160)
    interview_type: Literal["RH", "TECHNIQUE", "MANAGER", "TEST", "MISE_EN_SITUATION"] = "TECHNIQUE"
    evaluator_ids: list[int] = Field(default_factory=list)
    evaluator_names: list[str] = Field(default_factory=list)
    assigned_criteria: list[str] = Field(default_factory=list)
    proposed_slots: list[ProposedSlot] = Field(default_factory=list, max_length=4)


class ScheduleTableCardProps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offre_id: int = Field(gt=0)
    offre_title: str | None = Field(default=None, max_length=200)
    entries: list[ScheduleEntry] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    open_panel: OpenPanelDirective | None = None


class ScheduleTableCardBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["schedule_table_card"] = "schedule_table_card"
    props: ScheduleTableCardProps


# ---------------------------------------------------------------------------
# 4. interview_questions_card — Guide d'entretien ciblé par compétence (A7/A9)
# ---------------------------------------------------------------------------


class InterviewQuestionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=600)
    expected_signal: str | None = Field(default=None, max_length=400)
    source_citation: RagCitation | None = None


class QuestionGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competence: str = Field(min_length=1, max_length=160)
    category: Literal["TECHNIQUE", "RAISONNEMENT", "MISE_EN_SITUATION"]
    questions: list[InterviewQuestionItem] = Field(min_length=1)


class InterviewQuestionsCardProps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entretien_id: int | None = Field(default=None, gt=0)
    candidature_id: int = Field(gt=0)
    candidate_label: str = Field(min_length=1, max_length=160)
    groups: list[QuestionGroup] = Field(min_length=1)
    open_panel: OpenPanelDirective | None = None


class InterviewQuestionsCardBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["interview_questions_card"] = "interview_questions_card"
    props: InterviewQuestionsCardProps


# ---------------------------------------------------------------------------
# 5. channel_strategy_card (P1) — Stratégie de canaux & cabinet spécialisé (A3)
# ---------------------------------------------------------------------------


class StrategySource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    axis: Literal["marche", "secteur", "localisation", "canaux", "interne"]
    claim: str = Field(min_length=1, max_length=500)
    url: str | None = Field(default=None, max_length=500)
    excerpt: str = Field(min_length=1, max_length=800)
    consulted_at: str | None = Field(default=None, max_length=40)
    stale_warning: bool = False

    @field_validator("url")
    @classmethod
    def _validate_safe_public_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed:
            return None
        parsed = urlparse(trimmed)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            raise ValueError("Seules les URL publiques http:// ou https:// sont autorisées.")
        host = parsed.hostname.lower().rstrip(".")
        if host == "localhost" or host.endswith((".local", ".internal")):
            raise ValueError("Les hôtes locaux ou privés sont interdits dans les sources web.")
        try:
            ip = ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and (
            ip.is_private
            or ip.is_loopback
            or ip.is_unspecified
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
        ):
            raise ValueError("Les adresses IP privées ou loopback sont interdites.")
        return trimmed


class ChannelRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_code: Literal[
        "DIFFUSION_INTERNE",
        "PLATEFORME_EMPLOI",
        "RESEAUX_PROFESSIONNELS",
        "CABINET_SPECIALISE",
    ]
    label: str = Field(min_length=1, max_length=160)
    priority: int = Field(ge=1)
    score: float = Field(ge=0.0, le=100.0)
    guidance: str = Field(min_length=1, max_length=600)
    sources: list[StrategySource] = Field(default_factory=list)


class ChannelStrategyCardProps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offre_id: int = Field(gt=0)
    recommended_channels: list[ChannelRecommendation] = Field(default_factory=list)
    use_cabinet: bool = False
    cabinet_justification: str | None = Field(default=None, max_length=600)
    suggested_cabinets: list[str] = Field(default_factory=list)
    missing_axes: list[str] = Field(default_factory=list)
    open_panel: OpenPanelDirective | None = None


class ChannelStrategyCardBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["channel_strategy_card"] = "channel_strategy_card"
    props: ChannelStrategyCardProps


# ---------------------------------------------------------------------------
# 6. status_alert_card — États d'arrêt ETIC explicites
# ---------------------------------------------------------------------------


class StatusAlertCardProps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Literal[
        "NOT_FOUND",
        "MISSING_PARAMETER",
        "FORBIDDEN",
        "ESCALATED",
        "CLARIFICATION_REQUIRED",
        "ERROR",
    ]
    severity: Literal["info", "warning", "error"] = "warning"
    title: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=1000)
    recommended_actions: list[str] = Field(default_factory=list)
    missing_parameters: list[str] = Field(default_factory=list)
    clarification_choices: list[str] = Field(default_factory=list, max_length=2)


class StatusAlertCardBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["status_alert_card"] = "status_alert_card"
    props: StatusAlertCardProps


# ---------------------------------------------------------------------------
# 7. run_log_drawer — Tiroir d'observabilité transparente (ai_run_logs)
# ---------------------------------------------------------------------------


class RunLogDrawerProps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=64)
    assistant: AssistantCode
    total_duration_ms: int = Field(default=0, ge=0)
    total_tokens_in: int = Field(default=0, ge=0)
    total_tokens_out: int = Field(default=0, ge=0)
    steps: list[RunLogEntry] = Field(default_factory=list)


class RunLogDrawerBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["run_log_drawer"] = "run_log_drawer"
    props: RunLogDrawerProps


# Union discriminée fermée des 7 cartes autorisées pour le JSON Renderer Frontend.
UiBlock = Annotated[
    RagResultsCardBlock
    | ApprovalCardBlock
    | ScheduleTableCardBlock
    | InterviewQuestionsCardBlock
    | ChannelStrategyCardBlock
    | StatusAlertCardBlock
    | RunLogDrawerBlock,
    Field(discriminator="type"),
]

ALLOWED_UI_BLOCK_TYPES: frozenset[str] = frozenset(
    {
        "rag_results_card",
        "approval_card",
        "schedule_table_card",
        "interview_questions_card",
        "channel_strategy_card",
        "status_alert_card",
        "run_log_drawer",
    }
)


# ---------------------------------------------------------------------------
# Contrats HTTP des endpoints /api/assistant/*
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    """Requête envoyée au point d'entrée unique `POST /api/assistant/chat`."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = Field(default=None, gt=0)
    ecran: str | None = Field(default=None, max_length=120)
    offre_id: int | None = Field(default=None, gt=0)
    candidature_id: int | None = Field(default=None, gt=0)
    entretien_id: int | None = Field(default=None, gt=0)


class ChatResponse(BaseModel):
    """Réponse structurée unique consommée par `JsonUiRenderer.tsx` (FE-08)."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: int = Field(gt=0)
    run_id: str = Field(min_length=1, max_length=64)
    assistant: AssistantCode
    status: AssistantStatus
    message: str
    ui_blocks: list[UiBlock] = Field(default_factory=list)
    open_panel: OpenPanelDirective | None = None
    run_log: list[RunLogEntry] = Field(default_factory=list)


class ActionApprovalRequest(BaseModel):
    """Décision humaine sur une `approval_card` (`POST /api/assistant/actions/{id}/approve`)."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    comment: str | None = Field(default=None, max_length=1000)


class ActionApprovalResponse(BaseModel):
    """Résultat de la confirmation ou du rejet d'une action `interrupt()`."""

    model_config = ConfigDict(extra="forbid")

    action_id: str
    status: Literal["CONFIRMEE", "ANNULEE", "EXPIREE", "NOT_FOUND"]
    message: str
    run_id: str
    ui_blocks: list[UiBlock] = Field(default_factory=list)
    open_panel: OpenPanelDirective | None = None


class RunDetailResponse(BaseModel):
    """Trace détaillée d'une exécution (`GET /api/assistant/runs/{run_id}`)."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    conversation_id: int | None = None
    assistant: AssistantCode
    status: str
    total_duration_ms: int = Field(ge=0)
    total_tokens_in: int = Field(ge=0)
    total_tokens_out: int = Field(ge=0)
    steps: list[RunLogEntry] = Field(default_factory=list)


class FeedbackRequest(BaseModel):
    """Retour utilisateur 👍/👎 + correction (`POST /api/assistant/feedback`)."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: int = Field(gt=0)
    message_id: int | None = Field(default=None, gt=0)
    run_id: str | None = Field(default=None, max_length=64)
    rating: Literal[-1, 1]
    correction: str | None = Field(default=None, max_length=2000)


class FeedbackResponse(BaseModel):
    """Confirmation de l'enregistrement d'un feedback dans `ia_feedback`."""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(gt=0)
    conversation_id: int = Field(gt=0)
    message_id: int | None = None
    run_id: str | None = None
    rating: Literal[-1, 1]
    correction: str | None = None
    created_at: datetime


class ConversationSummaryRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    thread_id: str
    title: str
    updated_at: datetime
    created_at: datetime
    message_count: int = 0


class ConversationListRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ConversationSummaryRead] = Field(default_factory=list)
    total: int = 0


class ConversationMessageRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    role_message: str
    assistant: str | None = None
    run_id: str | None = None
    content_text: str
    ui_blocks: list[dict[str, Any]] = Field(default_factory=list)
    open_panel: dict[str, Any] | None = None
    status: str | None = None
    created_at: datetime


class ConversationDetailRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    thread_id: str
    title: str
    created_at: datetime
    updated_at: datetime
    messages: list[ConversationMessageRead] = Field(default_factory=list)
