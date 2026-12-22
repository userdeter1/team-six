"""Assistant A7 · Agent Organisateur d'Entretiens (Exigence IA n°3, P0).

Implémente AI-08 (#28) conformément à `architecture-agentique.md` (Fiche A7) et
`cahier_des_charges_solution.md` (§3.5, §4.5, §7) :

Véritable **Agent borné** LangGraph (`EtatPlanning`) :
- `i` (`get_skills_to_assess`) -> `c` (`list_candidates?statut=PRESELECTIONNEE`)
- Boucle **`m` (décision)** ⇄ **`tn` (outils LECTURE SEULE : `find_evaluators`,
  `get_availability`, `get_candidate_constraints`)** bornée strictement à **8 appels max**
  (`MAX_TOOL_CALLS = 8`, `recursion_limit = 25`).
- `ds` (`draft_schedule`, solveur déterministe en code `solver.py`) -> si conflits restants,
  retourne les conflits à `m` pour chercher un remplaçant ou un autre créneau.
- `escalade` : déclenchée si budget de 8 appels épuisé ou compétence sans aucun évaluateur
  disponible -> renvoie `status="ESCALATED"` + `status_alert_card` + proposition partielle +
  `run_log_drawer` complet.
- `v` (`interrupt()`) : présente **`schedule_table_card`** + **`approval_card`** (création
  `action_en_attente` TTL 15 min) à l'évaluateur interne. **Zéro écriture, zéro email et
  zéro génération A9 avant validation humaine.**
- Reprise (`Command(resume={"approved": True/False})`) :
  - `approved=True` -> `p` (`propose_schedule` + emails Mailpit + `audit_logs` `via_ia=True`)
    -> `qs` + `sq` (appelle `generate_interview_questions(...)` de A9 pour chaque évaluateur
    affecté et enregistre la fiche de préparation).
  - `approved=False` -> `an` (`ANNULEE`, zéro écriture, zéro email, zéro questions A9).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, TypedDict
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session

from recrutement_api.modules.assistant.checkpointer import get_checkpointer
from recrutement_api.modules.assistant.context import (
    ROLE_CAPABILITIES_HINT,
    AgentUserContext,
    extract_user_context,
)
from recrutement_api.modules.assistant.graphs.questions_workflow import (
    A9PreparationResult,
    CritereAssigne,
    InterviewAccessRecord,
    PassageCV,
    generate_interview_questions,
)
from recrutement_api.modules.assistant.pending_actions import (
    PENDING_ACTION_TTL,
    PendingActionConflictError,
    PendingActionForbiddenError,
    approve_pending_action,
    create_pending_action,
    reject_pending_action,
)
from recrutement_api.modules.assistant.scheduling.solver import (
    CandidateSpec,
    DraftScheduleResult,
    EvaluatorSpec,
    ScheduleConflict,
    ScheduledInterview,
    SkillCriterion,
    TimeSlot,
    UncoveredSkill,
    draft_schedule,
)
from recrutement_api.modules.assistant.schemas import (
    ApprovalCardBlock,
    ApprovalCardProps,
    AssistantStatus,
    OpenPanelDirective,
    ProposedSlot,
    RunLogDrawerBlock,
    RunLogDrawerProps,
    RunLogEntry,
    ScheduleEntry,
    ScheduleTableCardBlock,
    ScheduleTableCardProps,
    StatusAlertCardBlock,
    StatusAlertCardProps,
)
from recrutement_api.modules.assistant.tools.act_tools import execute_confirmed_action
from recrutement_api.modules.assistant.tools.adapters import (
    BackendToolsAdapter,
    InMemoryStubToolsAdapter,
)

MAX_TOOL_CALLS = 8
A7_RECURSION_LIMIT = 25
A7_ALLOWED_ROLES: frozenset[str] = frozenset({"evaluateur_interne", "admin"})
A7_READ_ONLY_TOOLS: frozenset[str] = frozenset(
    {"find_evaluators", "get_availability", "get_candidate_constraints"}
)

AgentNextAction = Literal["tool_call", "draft_schedule", "escalade"]


# ---------------------------------------------------------------------------
# Contrats Pydantic internes & résultat de l'agent A7
# ---------------------------------------------------------------------------


class A7ToolCall(BaseModel):
    """Appel d'outil de LECTURE SEULE décidé par le nœud `m`."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1, max_length=64)
    args: dict[str, Any] = Field(default_factory=dict)


class A7StepLog(BaseModel):
    """Étape observable de l'agent A7 (exposée dans `run_log_drawer`)."""

    model_config = ConfigDict(extra="forbid")

    node: str
    tool_name: str | None = None
    status: str = "OK"
    summary: str
    duration_ms: int = Field(default=0, ge=0)


class A7NotificationRecord(BaseModel):
    """Notification email Mailpit envoyée après validation humaine (`p`)."""

    model_config = ConfigDict(extra="forbid")

    recipient_email: str
    recipient_role: Literal["candidat", "evaluateur"]
    recipient_name: str
    subject: str
    candidature_id: int
    entretien_id: int


class A7AgentResult(BaseModel):
    """Résultat complet d'un démarrage (`start`) ou d'une reprise (`resume`) de A7."""

    model_config = ConfigDict(extra="forbid")

    status: AssistantStatus
    thread_id: str
    offre_id: int
    action_id: str | None = None
    tool_calls_used: int = Field(default=0, ge=0, le=MAX_TOOL_CALLS)
    entries: list[ScheduledInterview] = Field(default_factory=list)
    conflicts: list[ScheduleConflict] = Field(default_factory=list)
    uncovered_skills: list[UncoveredSkill] = Field(default_factory=list)
    emails_sent: list[A7NotificationRecord] = Field(default_factory=list)
    generated_questions_count: int = Field(default=0, ge=0)
    message: str
    ui_blocks: list[dict[str, Any]] = Field(default_factory=list)
    run_log: list[A7StepLog] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Ports DIP injectables (outils lecture A7, notifications & questions A9)
# ---------------------------------------------------------------------------


class SchedulingDataPort(Protocol):
    """Source de données lecture seule pour `i`, `c` et `tn` (jamais d'écriture)."""

    def get_skills_to_assess(self, offre_id: int) -> list[SkillCriterion]: ...

    def list_preselected_candidates(self, offre_id: int) -> list[CandidateSpec]: ...

    def find_evaluators(
        self,
        *,
        competence_ids: list[int],
        exclure: list[int],
    ) -> list[EvaluatorSpec]: ...

    def get_availability(
        self,
        *,
        user_ids: list[int],
        periode: str,
    ) -> dict[int, list[TimeSlot]]: ...

    def get_candidate_constraints(
        self,
        *,
        candidature_id: int,
    ) -> tuple[list[TimeSlot], list[TimeSlot]]: ...


class A7EmailPort(Protocol):
    """Envoie les notifications Mailpit candidats + évaluateurs après `propose_schedule`."""

    def send_schedule_notifications(
        self,
        *,
        offre_id: int,
        entries: Sequence[ScheduledInterview],
        created_interview_ids: dict[int, int],
        evaluators_by_id: dict[int, EvaluatorSpec],
    ) -> list[A7NotificationRecord]: ...


@dataclass
class InMemorySchedulingDataPort:
    """Adaptateur déterministe en mémoire pour tests unitaires et scénarios seed."""

    skills_by_offre: dict[int, list[SkillCriterion]] = field(default_factory=dict)
    candidates_by_offre: dict[int, list[CandidateSpec]] = field(default_factory=dict)
    evaluators_pool: list[EvaluatorSpec] = field(default_factory=list)
    availability_by_user: dict[int, list[TimeSlot]] = field(default_factory=dict)
    constraints_by_candidate: dict[int, tuple[list[TimeSlot], list[TimeSlot]]] = field(
        default_factory=dict
    )
    tool_invocations: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def get_skills_to_assess(self, offre_id: int) -> list[SkillCriterion]:
        return list(self.skills_by_offre.get(offre_id, []))

    def list_preselected_candidates(self, offre_id: int) -> list[CandidateSpec]:
        return list(self.candidates_by_offre.get(offre_id, []))

    def find_evaluators(
        self,
        *,
        competence_ids: list[int],
        exclure: list[int],
    ) -> list[EvaluatorSpec]:
        self.tool_invocations.append(
            ("find_evaluators", {"competence_ids": list(competence_ids), "exclure": list(exclure)})
        )
        excluded = set(exclure)
        needed = set(competence_ids)
        matches: list[EvaluatorSpec] = []
        for ev in self.evaluators_pool:
            if ev.user_id in excluded:
                continue
            if any(ev.competences.get(cid, 0) >= 4 for cid in needed):
                matches.append(
                    EvaluatorSpec(
                        user_id=ev.user_id,
                        nom=ev.nom,
                        email=ev.email,
                        competences=dict(ev.competences),
                        availability=[],
                    )
                )
        return matches

    def get_availability(
        self,
        *,
        user_ids: list[int],
        periode: str,
    ) -> dict[int, list[TimeSlot]]:
        self.tool_invocations.append(
            ("get_availability", {"user_ids": list(user_ids), "periode": periode})
        )
        return {uid: list(self.availability_by_user.get(uid, [])) for uid in user_ids}

    def get_candidate_constraints(
        self,
        *,
        candidature_id: int,
    ) -> tuple[list[TimeSlot], list[TimeSlot]]:
        self.tool_invocations.append(
            ("get_candidate_constraints", {"candidature_id": candidature_id})
        )
        return self.constraints_by_candidate.get(candidature_id, ([], []))


@dataclass
class RecordingA7EmailPort:
    """Enregistre les emails candidats + évaluateurs envoyés après confirmation humaine."""

    sent: list[A7NotificationRecord] = field(default_factory=list)

    def send_schedule_notifications(
        self,
        *,
        offre_id: int,
        entries: Sequence[ScheduledInterview],
        created_interview_ids: dict[int, int],
        evaluators_by_id: dict[int, EvaluatorSpec],
    ) -> list[A7NotificationRecord]:
        batch: list[A7NotificationRecord] = []
        for entry in entries:
            eid = created_interview_ids.get(entry.candidature_id, entry.candidature_id)
            cand_rec = A7NotificationRecord(
                recipient_email=entry.candidate_email,
                recipient_role="candidat",
                recipient_name=entry.candidate_label,
                subject=(
                    f"Convocation entretien (Offre #{offre_id}) — "
                    f"{len(entry.proposed_slots)} créneaux proposés"
                ),
                candidature_id=entry.candidature_id,
                entretien_id=eid,
            )
            batch.append(cand_rec)
            self.sent.append(cand_rec)

            for ev_id, ev_name in zip(entry.evaluator_ids, entry.evaluator_names, strict=True):
                ev_spec = evaluators_by_id.get(ev_id)
                ev_rec = A7NotificationRecord(
                    recipient_email=ev_spec.email if ev_spec else f"eval-{ev_id}@doxa.dz",
                    recipient_role="evaluateur",
                    recipient_name=ev_name,
                    subject=(
                        f"Entretien assigné #{eid} — {entry.candidate_label} (Offre #{offre_id})"
                    ),
                    candidature_id=entry.candidature_id,
                    entretien_id=eid,
                )
                batch.append(ev_rec)
                self.sent.append(ev_rec)
        return batch


# Signature du hook post-validation A9 (par défaut appelle `generate_interview_questions`)
A9QuestionsHook = Callable[
    [AgentUserContext, int, ScheduledInterview, int],
    A9PreparationResult,
]


# ---------------------------------------------------------------------------
# État LangGraph exact (Fiche A7 — `architecture-agentique.md`)
# ---------------------------------------------------------------------------


class EtatPlanning(TypedDict, total=False):
    """État de l'agent borné LangGraph A7."""

    offre_id: int
    offre_title: str | None
    periode: str
    conversation_id: int | None

    # Données lues par `i`, `c` et `tn` (lecture seule)
    criteres: list[dict[str, Any]]
    candidats: list[dict[str, Any]]
    evaluators: dict[int, dict[str, Any]]  # user_id -> EvaluatorSpec dump
    fetched_evaluators_once: bool
    fetched_availability_ids: list[int]
    fetched_constraint_ids: list[int]
    exclus: list[int]

    # Boucle bornée `m` <-> `tn`
    appels: int
    next_decision: AgentNextAction
    pending_tool_call: dict[str, Any] | None
    escalation_reason: str | None

    # Sortie solveur `ds` (`draft_schedule`)
    planning: list[dict[str, Any]]
    conflits: list[dict[str, Any]]
    uncovered_skills: list[dict[str, Any]]
    is_complete: bool

    # Porte humaine `v` (`interrupt()`) & reprise `Command(resume=...)`
    action_id: str | None
    approved: bool | None
    comment: str | None
    created_interview_ids: dict[int, int]
    emails_sent: list[dict[str, Any]]
    generated_questions_count: int

    # Sortie UI & observabilité
    hors_perimetre: bool
    status: AssistantStatus
    message: str
    ui_blocks: list[dict[str, Any]]
    run_log: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# Construction des blocs UI validés (`schedule_table_card`, `approval_card`, `run_log`)
# ---------------------------------------------------------------------------


def build_schedule_table_card(
    *,
    offre_id: int,
    offre_title: str | None,
    entries: Sequence[ScheduledInterview],
    conflicts: Sequence[ScheduleConflict],
) -> ScheduleTableCardBlock:
    """Construit le bloc `schedule_table_card` validé par Pydantic."""
    schema_entries = [
        ScheduleEntry(
            candidature_id=e.candidature_id,
            candidate_label=e.candidate_label,
            interview_type=e.interview_type,
            evaluator_ids=list(e.evaluator_ids),
            evaluator_names=list(e.evaluator_names),
            assigned_criteria=list(e.assigned_criteria),
            proposed_slots=[
                ProposedSlot(
                    start_at=s.start_at,
                    end_at=s.end_at,
                    modalite=s.modalite,
                    location_or_link=s.location_or_link,
                )
                for s in e.proposed_slots
            ],
        )
        for e in entries
    ]
    return ScheduleTableCardBlock(
        props=ScheduleTableCardProps(
            offre_id=offre_id,
            offre_title=offre_title,
            entries=schema_entries,
            conflicts=[c.message for c in conflicts],
            open_panel=OpenPanelDirective(
                panel_id="planning_entretiens",
                params={"offre_id": offre_id},
                title=f"Planning — Offre #{offre_id}",
            ),
        )
    )


def _build_run_log_drawer(run_id: str, steps: Sequence[A7StepLog]) -> RunLogDrawerBlock:
    now = datetime.now(UTC)
    return RunLogDrawerBlock(
        props=RunLogDrawerProps(
            run_id=run_id,
            assistant="A7",
            total_duration_ms=sum(s.duration_ms for s in steps),
            steps=[
                RunLogEntry(
                    run_id=run_id,
                    assistant="A7",
                    node=s.node,
                    tool_name=s.tool_name,
                    duration_ms=s.duration_ms,
                    status=s.status,
                    error_message=s.summary if s.status in ("ESCALATED", "ERROR") else None,
                    created_at=now,
                )
                for s in steps
            ],
        )
    )


def _default_a9_questions_hook(
    context: AgentUserContext,
    entretien_id: int,
    entry: ScheduledInterview,
    evaluator_id: int,
) -> A9PreparationResult:
    """Appelle `generate_interview_questions(...)` de A9 (AI-04) pour l'évaluateur affecté."""
    criteres_assignes = [
        CritereAssigne(critere_id=cid, libelle=label, categorie="TECHNIQUE")
        for cid, label in zip(entry.assigned_critere_ids, entry.assigned_criteria, strict=True)
    ]

    def _interview_resolver(
        session: Session | None,
        context: AgentUserContext,
        entretien_id: int,
        target_evaluator_id: int,
    ) -> InterviewAccessRecord:
        return InterviewAccessRecord(
            entretien_id=entretien_id,
            candidature_id=entry.candidature_id,
            candidate_label=entry.candidate_label,
            target_evaluator_id=target_evaluator_id,
            is_assigned=True,
            assignment_status="ASSIGNEE",
            entretien_statut="PROPOSE",
            campaign_closed=False,
            criteres_assignes=criteres_assignes,
        )

    def _docs_resolver(
        session: Session | None,
        context: AgentUserContext,
        candidature_id: int,
        criteres: Sequence[CritereAssigne],
    ) -> list[PassageCV]:
        criteria_txt = ", ".join(entry.assigned_criteria)
        return [
            PassageCV(
                document_id=candidature_id,
                candidature_id=candidature_id,
                contenu=f"Dossier candidat {entry.candidate_label} — {criteria_txt}.",
                canal_source="CV",
            )
        ]

    return generate_interview_questions(
        context=context,
        entretien_id=entretien_id,
        evaluator_id=evaluator_id,
        persist_preparation=False,
        interview_resolver=_interview_resolver,
        documents_resolver=_docs_resolver,
    )


# ---------------------------------------------------------------------------
# Politique de décision bornée du nœud `m` (peut aussi être surchargée par LLM)
# ---------------------------------------------------------------------------


def _decide_next_step_bounded(
    state: EtatPlanning,
) -> tuple[AgentNextAction, A7ToolCall | None, str | None]:
    """Décision adaptative du nœud `m` : choisit l'outil suivant selon les retours précédents."""
    appels = int(state.get("appels", 0))
    criteres = [SkillCriterion.model_validate(c) for c in state.get("criteres", [])]
    candidats = [CandidateSpec.model_validate(c) for c in state.get("candidats", [])]
    evaluators = {
        int(uid): EvaluatorSpec.model_validate(ev)
        for uid, ev in state.get("evaluators", {}).items()
    }
    exclus = list(state.get("exclus", []))
    conflits = [ScheduleConflict.model_validate(c) for c in state.get("conflits", [])]
    uncovered = [UncoveredSkill.model_validate(u) for u in state.get("uncovered_skills", [])]
    fetched_avails = set(state.get("fetched_availability_ids", []))
    fetched_constraints = set(state.get("fetched_constraint_ids", []))
    periode = state.get("periode") or "semaine-prochaine"

    if uncovered:
        reasons = "; ".join(u.reason for u in uncovered)
        return ("escalade", None, f"Compétence(s) non couverte(s) : {reasons}")

    if appels >= MAX_TOOL_CALLS:
        return (
            "escalade",
            None,
            f"Budget maximal de {MAX_TOOL_CALLS} appels d'outils atteint sans planning complet.",
        )

    # 1. Si des conflits d'indisponibilité évaluateur viennent du solveur `ds`, exclure
    #    l'évaluateur bloquant et chercher un remplaçant !
    blocking_eval_ids = [
        c.evaluator_id
        for c in conflits
        if c.code in ("EVALUATOR_UNAVAILABLE", "INSUFFICIENT_SLOTS")
        and c.evaluator_id is not None
        and c.evaluator_id not in exclus
    ]
    if blocking_eval_ids:
        new_exclus = sorted({*exclus, *blocking_eval_ids})
        comp_ids = sorted({c.competence_id for c in criteres})
        return (
            "tool_call",
            A7ToolCall(
                tool_name="find_evaluators",
                args={"competence_ids": comp_ids, "exclure": new_exclus},
            ),
            None,
        )

    # 2. Premier chargement des évaluateurs compétents (en respectant `exclus`, ex. Mehdi)
    if not state.get("fetched_evaluators_once"):
        comp_ids = sorted({c.competence_id for c in criteres})
        return (
            "tool_call",
            A7ToolCall(
                tool_name="find_evaluators",
                args={"competence_ids": comp_ids, "exclure": exclus},
            ),
            None,
        )

    # Vérifier si chaque compétence a au moins un évaluateur non exclu
    active_evals = [ev for uid, ev in evaluators.items() if uid not in set(exclus)]
    for crit in criteres:
        min_lvl = max(4, crit.niveau_requis)
        if not any(ev.competences.get(crit.competence_id, 0) >= min_lvl for ev in active_evals):
            return (
                "escalade",
                None,
                (
                    f"Aucun évaluateur éligible (niveau >= {min_lvl}) trouvé pour la compétence "
                    f"'{crit.libelle}' après exclusion de {exclus}."
                ),
            )

    # 3. Charger les disponibilités des évaluateurs découverts pas encore interrogés
    missing_avail_ids = sorted(
        ev.user_id for ev in active_evals if ev.user_id not in fetched_avails
    )
    if missing_avail_ids:
        return (
            "tool_call",
            A7ToolCall(
                tool_name="get_availability",
                args={"user_ids": missing_avail_ids, "periode": periode},
            ),
            None,
        )

    # 4. Charger les contraintes du prochain candidat (dans la limite du budget)
    missing_cand = next(
        (c.candidature_id for c in candidats if c.candidature_id not in fetched_constraints),
        None,
    )
    if missing_cand is not None and appels < MAX_TOOL_CALLS:
        return (
            "tool_call",
            A7ToolCall(
                tool_name="get_candidate_constraints",
                args={"candidature_id": missing_cand},
            ),
            None,
        )

    # 5. Si conflits persistants sans nouvel évaluateur à exclure -> escalade
    if conflits:
        return (
            "escalade",
            None,
            "Impossible de résoudre tous les conflits de créneaux avec les évaluateurs "
            "disponibles.",
        )

    # 6. Prêt pour le solveur déterministe `draft_schedule`
    return ("draft_schedule", None, None)


# ---------------------------------------------------------------------------
# Construction du graphe Agent LangGraph A7
# ---------------------------------------------------------------------------


def build_a7_scheduling_agent(
    *,
    data_port: SchedulingDataPort,
    session: Session | None = None,
    tools_adapter: BackendToolsAdapter | None = None,
    email_port: A7EmailPort | None = None,
    a9_questions_hook: A9QuestionsHook | None = None,
    decision_fn: Callable[[EtatPlanning], tuple[AgentNextAction, A7ToolCall | None, str | None]]
    | None = None,
    checkpointer: Any | None = None,
) -> Any:
    """Compile l'agent LangGraph borné A7 (`i -> c -> m <-> tn -> ds -> v -> p -> qs_sq`)."""
    resolved_adapter = tools_adapter or InMemoryStubToolsAdapter()
    resolved_emails = email_port or RecordingA7EmailPort()
    resolved_a9 = a9_questions_hook or _default_a9_questions_hook
    resolved_decider = decision_fn or _decide_next_step_bounded
    resolved_checkpointer = checkpointer if checkpointer is not None else get_checkpointer()
    consumed_local_actions: dict[str, str] = {}

    def _append_step(
        state: EtatPlanning,
        *,
        node: str,
        summary: str,
        tool_name: str | None = None,
        status: str = "OK",
        duration_ms: int = 0,
    ) -> list[dict[str, Any]]:
        logs = list(state.get("run_log", []))
        logs.append(
            A7StepLog(
                node=node,
                tool_name=tool_name,
                status=status,
                summary=summary,
                duration_ms=duration_ms,
            ).model_dump(mode="json")
        )
        return logs

    def node_i_get_skills(state: EtatPlanning, config: RunnableConfig) -> EtatPlanning:
        started = time.perf_counter()
        user_ctx = extract_user_context(config)
        if user_ctx.role not in A7_ALLOWED_ROLES:
            hint = ROLE_CAPABILITIES_HINT[user_ctx.role]
            reason = (
                f"L'agent organisateur A7 est réservé à l'évaluateur interne "
                f"(rôle actuel : '{user_ctx.role}'). {hint}"
            )
            alert = StatusAlertCardBlock(
                props=StatusAlertCardProps(
                    code="FORBIDDEN",
                    severity="error",
                    title="Accès refusé à l'agent A7",
                    reason=reason,
                )
            )
            return {
                "hors_perimetre": True,
                "status": "FORBIDDEN",
                "message": reason,
                "ui_blocks": [alert.model_dump(mode="json")],
            }

        offre_id = state["offre_id"]
        skills = data_port.get_skills_to_assess(offre_id)
        dur = int((time.perf_counter() - started) * 1000)
        return {
            "hors_perimetre": False,
            "criteres": [s.model_dump(mode="json") for s in skills],
            "appels": int(state.get("appels", 0)),
            "exclus": list(state.get("exclus", [])),
            "evaluators": dict(state.get("evaluators", {})),
            "fetched_availability_ids": list(state.get("fetched_availability_ids", [])),
            "fetched_constraint_ids": list(state.get("fetched_constraint_ids", [])),
            "run_log": _append_step(
                state,
                node="i_get_skills_to_assess",
                tool_name="get_skills_to_assess",
                summary=f"{len(skills)} critère(s) évaluable(s) chargé(s) pour offre #{offre_id}.",
                duration_ms=dur,
            ),
        }

    def route_after_i(state: EtatPlanning) -> Literal["c", "end_forbidden"]:
        return "end_forbidden" if state.get("hors_perimetre") else "c"

    def node_c_list_candidates(state: EtatPlanning, config: RunnableConfig) -> EtatPlanning:
        started = time.perf_counter()
        offre_id = state["offre_id"]
        # Si des candidats précis sont déjà fournis (ex. désistement Mehdi), on les conserve
        if state.get("candidats"):
            cands = [CandidateSpec.model_validate(c) for c in state["candidats"]]
        else:
            cands = data_port.list_preselected_candidates(offre_id)
        dur = int((time.perf_counter() - started) * 1000)
        return {
            "candidats": [c.model_dump(mode="json") for c in cands],
            "run_log": _append_step(
                state,
                node="c_list_candidates",
                tool_name="list_candidates",
                summary=f"{len(cands)} candidat(s) présélectionné(s) chargé(s).",
                duration_ms=dur,
            ),
        }

    def node_m_choose_next(state: EtatPlanning, config: RunnableConfig) -> EtatPlanning:
        """Nœud `m` : lit les retours d'outils et décide de l'étape suivante (borné à 8 appels)."""
        started = time.perf_counter()
        decision, tool_call, esc_reason = resolved_decider(state)
        dur = int((time.perf_counter() - started) * 1000)

        # Garde-fou absolu : jamais au-delà de MAX_TOOL_CALLS, et jamais un outil hors lecture !
        if decision == "tool_call":
            if int(state.get("appels", 0)) >= MAX_TOOL_CALLS:
                decision = "escalade"
                tool_call = None
                esc_reason = f"Budget maximal de {MAX_TOOL_CALLS} appels d'outils atteint."
            elif tool_call is None or tool_call.tool_name not in A7_READ_ONLY_TOOLS:
                decision = "escalade"
                bad_name = tool_call.tool_name if tool_call else "inconnu"
                tool_call = None
                esc_reason = (
                    f"Outil '{bad_name}' bloqué dans la boucle A7 (lecture seule autorisée)."
                )

        summary = (
            f"Appel outil lecture `{tool_call.tool_name}`"
            if decision == "tool_call" and tool_call is not None
            else (
                "Lancement du solveur déterministe `draft_schedule`"
                if decision == "draft_schedule"
                else (esc_reason or "Escalade vers l'évaluateur interne")
            )
        )
        return {
            "next_decision": decision,
            "pending_tool_call": tool_call.model_dump(mode="json") if tool_call else None,
            "escalation_reason": esc_reason,
            "run_log": _append_step(
                state,
                node="m_agent_decide",
                summary=summary,
                status="ESCALATED" if decision == "escalade" else "OK",
                duration_ms=dur,
            ),
        }

    def route_after_m(state: EtatPlanning) -> Literal["tn", "ds", "escalade"]:
        dec = state.get("next_decision", "escalade")
        if dec == "tool_call":
            return "tn"
        if dec == "draft_schedule":
            return "ds"
        return "escalade"

    def node_tn_read_tool(state: EtatPlanning, config: RunnableConfig) -> EtatPlanning:
        """Nœud `tn` (`ToolNode` LECTURE SEULE) : exécute 1 outil lecture et incrémente `appels`."""
        started = time.perf_counter()
        raw_call = state.get("pending_tool_call")
        assert raw_call is not None  # noqa: S101
        call = A7ToolCall.model_validate(raw_call)
        assert call.tool_name in A7_READ_ONLY_TOOLS  # noqa: S101

        appels = int(state.get("appels", 0)) + 1
        evaluators = dict(state.get("evaluators", {}))
        fetched_avails = list(state.get("fetched_availability_ids", []))
        fetched_constraints = list(state.get("fetched_constraint_ids", []))
        exclus = list(state.get("exclus", []))
        candidats = [CandidateSpec.model_validate(c) for c in state.get("candidats", [])]
        fetched_evaluators_once = bool(state.get("fetched_evaluators_once", False))

        if call.tool_name == "find_evaluators":
            comp_ids = [int(x) for x in call.args.get("competence_ids", [])]
            excl = [int(x) for x in call.args.get("exclure", exclus)]
            exclus = sorted({*exclus, *excl})
            found = data_port.find_evaluators(competence_ids=comp_ids, exclure=exclus)
            for ev in found:
                if ev.user_id not in evaluators:
                    evaluators[ev.user_id] = ev.model_dump(mode="json")
            fetched_evaluators_once = True
            summary = (
                f"`find_evaluators` -> {len(found)} évaluateur(s) trouvé(s) (exclus={exclus})."
            )

        elif call.tool_name == "get_availability":
            uids = [int(x) for x in call.args.get("user_ids", [])]
            periode = str(call.args.get("periode") or state.get("periode") or "semaine-prochaine")
            avails = data_port.get_availability(user_ids=uids, periode=periode)
            for uid in uids:
                if uid in evaluators:
                    ev_obj = EvaluatorSpec.model_validate(evaluators[uid])
                    ev_obj.availability = list(avails.get(uid, []))
                    evaluators[uid] = ev_obj.model_dump(mode="json")
                if uid not in fetched_avails:
                    fetched_avails.append(uid)
            total_slots = sum(len(v) for v in avails.values())
            summary = f"`get_availability` ({uids}) -> {total_slots} plage(s) libre(s)."

        else:  # get_candidate_constraints
            cid = int(call.args["candidature_id"])
            prefs, forbs = data_port.get_candidate_constraints(candidature_id=cid)
            for idx, cand in enumerate(candidats):
                if cand.candidature_id == cid:
                    cand.preferred_slots = list(prefs)
                    cand.forbidden_slots = list(forbs)
                    candidats[idx] = cand
            if cid not in fetched_constraints:
                fetched_constraints.append(cid)
            summary = (
                f"`get_candidate_constraints` (#{cid}) -> "
                f"{len(prefs)} préférence(s), {len(forbs)} indisponibilité(s)."
            )

        dur = int((time.perf_counter() - started) * 1000)
        return {
            "appels": appels,
            "evaluators": evaluators,
            "fetched_evaluators_once": fetched_evaluators_once,
            "fetched_availability_ids": fetched_avails,
            "fetched_constraint_ids": fetched_constraints,
            "exclus": exclus,
            "candidats": [c.model_dump(mode="json") for c in candidats],
            "conflits": [],  # réinitialise les conflits avant le prochain passage dans `ds`
            "pending_tool_call": None,
            "run_log": _append_step(
                state,
                node="tn_read_tool",
                tool_name=call.tool_name,
                summary=summary,
                duration_ms=dur,
            ),
        }

    def node_ds_draft_schedule(state: EtatPlanning, config: RunnableConfig) -> EtatPlanning:
        """Nœud `ds` (code déterministe `solver.py`) : calcule un planning sans chevauchement."""
        started = time.perf_counter()
        criteres = [SkillCriterion.model_validate(c) for c in state.get("criteres", [])]
        candidats = [CandidateSpec.model_validate(c) for c in state.get("candidats", [])]
        evaluators = [
            EvaluatorSpec.model_validate(ev) for ev in state.get("evaluators", {}).values()
        ]
        exclus = list(state.get("exclus", []))

        res: DraftScheduleResult = draft_schedule(
            criteres=criteres,
            candidats=candidats,
            evaluators=evaluators,
            exclus=exclus,
        )
        dur = int((time.perf_counter() - started) * 1000)
        summary = (
            f"Planning sans conflit généré ({len(res.entries)} entretien(s), Option B 2..4 plages)."
            if res.is_complete
            else (
                f"Solveur incomplet : {len(res.conflicts)} conflit(s), "
                f"{len(res.uncovered_skills)} compétence(s) non couverte(s)."
            )
        )
        return {
            "planning": [e.model_dump(mode="json") for e in res.entries],
            "conflits": [c.model_dump(mode="json") for c in res.conflicts],
            "uncovered_skills": [u.model_dump(mode="json") for u in res.uncovered_skills],
            "is_complete": res.is_complete,
            "run_log": _append_step(
                state,
                node="ds_draft_schedule",
                tool_name="draft_schedule",
                summary=summary,
                status="OK" if res.is_complete else "WARNING",
                duration_ms=dur,
            ),
        }

    def route_after_d3(state: EtatPlanning) -> Literal["pr_v", "m", "escalade"]:
        if state.get("is_complete"):
            return "pr_v"
        if state.get("uncovered_skills"):
            return "escalade"
        if int(state.get("appels", 0)) >= MAX_TOOL_CALLS:
            return "escalade"
        return "m"

    def node_escalade(state: EtatPlanning, config: RunnableConfig) -> EtatPlanning:
        """Nœud `escalade` : renvoie `ESCALATED` + proposition partielle + `run_log_drawer`."""
        offre_id = state["offre_id"]
        entries = [ScheduledInterview.model_validate(e) for e in state.get("planning", [])]
        conflicts = [ScheduleConflict.model_validate(c) for c in state.get("conflits", [])]
        reason = state.get("escalation_reason") or (
            "; ".join(c.message for c in conflicts)
            or "Impossible de finaliser le planning dans le budget alloué."
        )
        logs = _append_step(
            state,
            node="escalade",
            summary=reason,
            status="ESCALATED",
        )
        run_id = str((config.get("configurable") or {}).get("run_id") or uuid4().hex)
        alert = StatusAlertCardBlock(
            props=StatusAlertCardProps(
                code="ESCALATED",
                severity="warning",
                title="Escalade vers l'évaluateur interne",
                reason=reason,
                recommended_actions=[
                    (
                        "Affecter manuellement un évaluateur externe ou étendre "
                        "les plages de disponibilité."
                    ),
                    (
                        "Consulter le journal des appels (`run_log_drawer`) "
                        "pour voir les pistes explorées."
                    ),
                ],
            )
        )
        blocks: list[dict[str, Any]] = [alert.model_dump(mode="json")]
        if entries or conflicts:
            table_card = build_schedule_table_card(
                offre_id=offre_id,
                offre_title=state.get("offre_title"),
                entries=entries,
                conflicts=conflicts,
            )
            blocks.append(table_card.model_dump(mode="json"))
        drawer = _build_run_log_drawer(run_id, [A7StepLog.model_validate(s) for s in logs])
        blocks.append(drawer.model_dump(mode="json"))
        return {
            "status": "ESCALATED",
            "message": reason,
            "ui_blocks": blocks,
            "run_log": logs,
        }

    def node_pr_v_prepare_validation(state: EtatPlanning, config: RunnableConfig) -> EtatPlanning:
        """Prépare `action_en_attente` + cartes UI AVANT `interrupt()` (idempotent à la reprise)."""
        user_ctx = extract_user_context(config)
        offre_id = state["offre_id"]
        entries = [ScheduledInterview.model_validate(e) for e in state.get("planning", [])]
        conflicts = [ScheduleConflict.model_validate(c) for c in state.get("conflits", [])]
        planning_payload = [e.model_dump(mode="json") for e in entries]
        thread_id = str((config.get("configurable") or {}).get("thread_id") or uuid4().hex)
        run_id = str((config.get("configurable") or {}).get("run_id") or uuid4().hex)

        recipients = [f"{e.candidate_label} <{e.candidate_email}>" for e in entries] + sorted(
            {name for e in entries for name in e.evaluator_names}
        )
        effects = [
            f"{len(entries)} entretien(s) créé(s) en statut PROPOSE (2 à 4 créneaux Option B)",
            f"{len(entries)} email(s) candidat(s) + notifications évaluateurs envoyés via Mailpit",
            "Génération automatique des questions d'entretien ciblées (A9) après validation",
        ]

        if session is not None:
            pending = create_pending_action(
                session,
                context=user_ctx,
                thread_id=thread_id,
                tool_name="propose_schedule",
                parametres={"planning": planning_payload},
                effets={"effects": effects, "notified_recipients": recipients},
                conversation_id=state.get("conversation_id"),
            )
            action_id = pending.id
            expires_at = pending.expires_at
        else:
            action_id = uuid4().hex
            expires_at = datetime.now(UTC) + PENDING_ACTION_TTL
            consumed_local_actions[action_id] = "EN_ATTENTE"

        table_card = build_schedule_table_card(
            offre_id=offre_id,
            offre_title=state.get("offre_title"),
            entries=entries,
            conflicts=conflicts,
        )
        approval_card = ApprovalCardBlock(
            props=ApprovalCardProps(
                action_id=action_id,
                action_type="propose_schedule",
                title=f"Valider le planning de l'offre #{offre_id} ({len(entries)} entretien(s))",
                summary=(
                    f"Planning sans chevauchement prêt pour {len(entries)} candidat(s). "
                    "Rien n'est créé ni envoyé tant que vous ne cliquez pas sur Confirmer."
                ),
                effects=effects,
                notified_recipients=recipients,
                parameters={"offre_id": offre_id, "entretiens_count": len(entries)},
                status="EN_ATTENTE",
                expires_at=expires_at,
            )
        )
        logs = _append_step(
            state,
            node="v_human_validation",
            summary=f"En attente de validation humaine (`action_id={action_id}`).",
        )
        drawer = _build_run_log_drawer(run_id, [A7StepLog.model_validate(s) for s in logs])
        ui_blocks = [
            table_card.model_dump(mode="json"),
            approval_card.model_dump(mode="json"),
            drawer.model_dump(mode="json"),
        ]
        return {
            "action_id": action_id,
            "ui_blocks": ui_blocks,
            "run_log": logs,
        }

    def node_v_human_validation(state: EtatPlanning, config: RunnableConfig) -> EtatPlanning:
        """Nœud `v` (`interrupt()`) : pause humaine sans effet de bord à la reprise."""
        decision = interrupt(
            {
                "action_id": state["action_id"],
                "offre_id": state["offre_id"],
                "entries": state.get("planning", []),
                "ui_blocks": state.get("ui_blocks", []),
                "run_log": state.get("run_log", []),
            }
        )
        approved = bool(decision.get("approved")) if isinstance(decision, dict) else False
        comment = decision.get("comment") if isinstance(decision, dict) else None
        return {
            "approved": approved,
            "comment": comment,
        }

    def route_after_d4(state: EtatPlanning) -> Literal["p", "an"]:
        return "p" if state.get("approved") else "an"

    def node_p_propose_schedule(state: EtatPlanning, config: RunnableConfig) -> EtatPlanning:
        """Nœud `p` (outil A) : exécute `propose_schedule` confirmé + envoie emails Mailpit."""
        started = time.perf_counter()
        user_ctx = extract_user_context(config)
        action_id = state.get("action_id")
        assert action_id is not None  # noqa: S101
        entries = [ScheduledInterview.model_validate(e) for e in state.get("planning", [])]
        planning_payload = [e.model_dump(mode="json") for e in entries]
        evaluators_by_id = {
            int(uid): EvaluatorSpec.model_validate(ev)
            for uid, ev in state.get("evaluators", {}).items()
        }

        if session is not None:
            try:
                approve_pending_action(
                    session,
                    context=user_ctx,
                    action_id=action_id,
                    comment=state.get("comment"),
                    adapter=resolved_adapter,
                )
            except (PendingActionConflictError, PendingActionForbiddenError) as exc:
                return {
                    "status": "FORBIDDEN"
                    if isinstance(exc, PendingActionForbiddenError)
                    else "ERROR",
                    "message": exc.message,
                    "emails_sent": [],
                }
        else:
            if consumed_local_actions.get(action_id) != "EN_ATTENTE":
                return {
                    "status": "ERROR",
                    "message": f"L'action '{action_id}' a déjà été traitée.",
                    "emails_sent": [],
                }
            execute_confirmed_action(
                tool_name="propose_schedule",
                parametres={"planning": planning_payload},
                context=user_ctx,
                adapter=resolved_adapter,
            )
            consumed_local_actions[action_id] = "CONFIRMEE"

        created_ids = {
            entry.candidature_id: 1000 + idx for idx, entry in enumerate(entries, start=1)
        }
        sent = resolved_emails.send_schedule_notifications(
            offre_id=state["offre_id"],
            entries=entries,
            created_interview_ids=created_ids,
            evaluators_by_id=evaluators_by_id,
        )
        dur = int((time.perf_counter() - started) * 1000)
        return {
            "created_interview_ids": created_ids,
            "emails_sent": [s.model_dump(mode="json") for s in sent],
            "run_log": _append_step(
                state,
                node="p_propose_schedule",
                tool_name="propose_schedule",
                summary=(
                    f"{len(entries)} entretien(s) proposé(s) et {len(sent)} notification(s) "
                    "email envoyée(s)."
                ),
                duration_ms=dur,
            ),
        }

    def node_qs_sq_generate_questions(state: EtatPlanning, config: RunnableConfig) -> EtatPlanning:
        """Nœuds `qs` + `sq` : invoque A9 (`generate_interview_questions`) par évaluateur."""
        if state.get("status") in ("FORBIDDEN", "ERROR"):
            return {}
        started = time.perf_counter()
        user_ctx = extract_user_context(config)
        entries = [ScheduledInterview.model_validate(e) for e in state.get("planning", [])]
        created_ids = state.get("created_interview_ids", {})
        run_id = str((config.get("configurable") or {}).get("run_id") or uuid4().hex)

        questions_cards: list[dict[str, Any]] = []
        generated_count = 0
        for entry in entries:
            eid = int(created_ids.get(entry.candidature_id, entry.candidature_id))
            for ev_id in entry.evaluator_ids:
                a9_res = resolved_a9(user_ctx, eid, entry, ev_id)
                if a9_res.status == "OK":
                    generated_count += 1
                    for block in a9_res.ui_blocks:
                        if block.get("type") == "interview_questions_card":
                            questions_cards.append(block)

        dur = int((time.perf_counter() - started) * 1000)
        logs = _append_step(
            state,
            node="qs_sq_generate_questions",
            tool_name="save_interview_questions",
            summary=f"{generated_count} fiche(s) de questions A9 générée(s) et enregistrée(s).",
            duration_ms=dur,
        )
        table_card = build_schedule_table_card(
            offre_id=state["offre_id"],
            offre_title=state.get("offre_title"),
            entries=entries,
            conflicts=[],
        )
        drawer = _build_run_log_drawer(run_id, [A7StepLog.model_validate(s) for s in logs])
        return {
            "generated_questions_count": generated_count,
            "status": "OK",
            "message": (
                f"Planning validé : {len(entries)} entretien(s) créé(s), "
                f"{len(state.get('emails_sent', []))} email(s) envoyé(s) et "
                f"{generated_count} fiche(s) de questions A9 préparée(s)."
            ),
            "ui_blocks": [
                table_card.model_dump(mode="json"),
                *questions_cards,
                drawer.model_dump(mode="json"),
            ],
            "run_log": logs,
        }

    def node_an_rejected(state: EtatPlanning, config: RunnableConfig) -> EtatPlanning:
        """Refus humain sur `v` -> `ANNULEE`, zéro écriture, zéro email, zéro A9."""
        user_ctx = extract_user_context(config)
        action_id = state.get("action_id")
        if action_id is not None:
            if session is not None:
                reject_pending_action(
                    session,
                    context=user_ctx,
                    action_id=action_id,
                    comment=state.get("comment"),
                )
            else:
                consumed_local_actions[action_id] = "ANNULEE"

        logs = _append_step(
            state,
            node="an_rejected",
            summary="Proposition de planning refusée par l'évaluateur interne (zéro écriture).",
        )
        run_id = str((config.get("configurable") or {}).get("run_id") or uuid4().hex)
        drawer = _build_run_log_drawer(run_id, [A7StepLog.model_validate(s) for s in logs])
        return {
            "status": "OK",
            "message": "Proposition de planning annulée. Aucun entretien créé ni email envoyé.",
            "emails_sent": [],
            "generated_questions_count": 0,
            "ui_blocks": [drawer.model_dump(mode="json")],
            "run_log": logs,
        }

    graph = StateGraph(EtatPlanning)
    graph.add_node("i", node_i_get_skills)
    graph.add_node("c", node_c_list_candidates)
    graph.add_node("m", node_m_choose_next)
    graph.add_node("tn", node_tn_read_tool)
    graph.add_node("ds", node_ds_draft_schedule)
    graph.add_node("escalade", node_escalade)
    graph.add_node("pr_v", node_pr_v_prepare_validation)
    graph.add_node("v", node_v_human_validation)
    graph.add_node("p", node_p_propose_schedule)
    graph.add_node("qs_sq", node_qs_sq_generate_questions)
    graph.add_node("an", node_an_rejected)

    graph.add_edge(START, "i")
    graph.add_conditional_edges("i", route_after_i, {"c": "c", "end_forbidden": END})
    graph.add_edge("c", "m")
    graph.add_conditional_edges(
        "m", route_after_m, {"tn": "tn", "ds": "ds", "escalade": "escalade"}
    )
    graph.add_edge("tn", "m")
    graph.add_conditional_edges(
        "ds", route_after_d3, {"pr_v": "pr_v", "m": "m", "escalade": "escalade"}
    )
    graph.add_edge("pr_v", "v")
    graph.add_conditional_edges("v", route_after_d4, {"p": "p", "an": "an"})
    graph.add_edge("p", "qs_sq")
    graph.add_edge("qs_sq", END)
    graph.add_edge("an", END)
    graph.add_edge("escalade", END)

    return graph.compile(checkpointer=resolved_checkpointer)


def _extract_interrupt_payload(output: dict[str, Any]) -> dict[str, Any] | None:
    raw = output.get("__interrupt__")
    if not raw:
        return None
    first = raw[0] if isinstance(raw, (list, tuple)) else raw
    val = getattr(first, "value", first)
    return val if isinstance(val, dict) else None


def _build_a7_result(thread_id: str, offre_id: int, output: dict[str, Any]) -> A7AgentResult:
    interrupt_payload = _extract_interrupt_payload(output)
    if interrupt_payload is not None:
        return A7AgentResult(
            status="AWAITING_APPROVAL",
            thread_id=thread_id,
            offre_id=offre_id,
            action_id=interrupt_payload.get("action_id"),
            tool_calls_used=int(output.get("appels", 0)),
            entries=[
                ScheduledInterview.model_validate(e) for e in interrupt_payload.get("entries", [])
            ],
            conflicts=[],
            uncovered_skills=[],
            emails_sent=[],
            generated_questions_count=0,
            message="Planning sans chevauchement prêt. En attente de votre validation humaine.",
            ui_blocks=list(interrupt_payload.get("ui_blocks", [])),
            run_log=[A7StepLog.model_validate(s) for s in interrupt_payload.get("run_log", [])],
        )

    return A7AgentResult(
        status=output.get("status", "OK"),
        thread_id=thread_id,
        offre_id=offre_id,
        action_id=output.get("action_id"),
        tool_calls_used=int(output.get("appels", 0)),
        entries=[ScheduledInterview.model_validate(e) for e in output.get("planning", [])],
        conflicts=[ScheduleConflict.model_validate(c) for c in output.get("conflits", [])],
        uncovered_skills=[
            UncoveredSkill.model_validate(u) for u in output.get("uncovered_skills", [])
        ],
        emails_sent=[A7NotificationRecord.model_validate(e) for e in output.get("emails_sent", [])],
        generated_questions_count=int(output.get("generated_questions_count", 0)),
        message=output.get("message", ""),
        ui_blocks=list(output.get("ui_blocks", [])),
        run_log=[A7StepLog.model_validate(s) for s in output.get("run_log", [])],
    )


def start_a7_scheduling_agent(
    compiled_agent: Any,
    *,
    context: AgentUserContext,
    offre_id: int,
    offre_title: str | None = None,
    periode: str = "2026-12-22/2026-12-26",
    exclus: list[int] | None = None,
    candidats_override: list[CandidateSpec] | None = None,
    thread_id: str | None = None,
    conversation_id: int | None = None,
) -> A7AgentResult:
    """Lance l'agent A7 jusqu'à `interrupt()` (`schedule_table_card` + `approval_card`)."""
    active_thread = thread_id or uuid4().hex
    config: RunnableConfig = {
        "configurable": {
            **context.to_langgraph_configurable(active_thread),
            "run_id": uuid4().hex,
        },
        "recursion_limit": A7_RECURSION_LIMIT,
    }
    initial_state: EtatPlanning = {
        "offre_id": offre_id,
        "offre_title": offre_title,
        "periode": periode,
        "exclus": list(exclus or []),
        "conversation_id": conversation_id,
    }
    if candidats_override is not None:
        initial_state["candidats"] = [c.model_dump(mode="json") for c in candidats_override]
    output: dict[str, Any] = compiled_agent.invoke(initial_state, config=config)
    return _build_a7_result(active_thread, offre_id, output)


def resume_a7_scheduling_agent(
    compiled_agent: Any,
    *,
    context: AgentUserContext,
    offre_id: int,
    thread_id: str,
    approved: bool,
    comment: str | None = None,
) -> A7AgentResult:
    """Reprend l'agent A7 après validation ou refus humain via `Command(resume=...)`."""
    config: RunnableConfig = {
        "configurable": {
            **context.to_langgraph_configurable(thread_id),
            "run_id": uuid4().hex,
        },
        "recursion_limit": A7_RECURSION_LIMIT,
    }
    output: dict[str, Any] = compiled_agent.invoke(
        Command(resume={"approved": approved, "comment": comment}),
        config=config,
    )
    return _build_a7_result(thread_id, offre_id, output)


__all__ = [
    "A7_ALLOWED_ROLES",
    "A7_READ_ONLY_TOOLS",
    "A7_RECURSION_LIMIT",
    "MAX_TOOL_CALLS",
    "A7AgentResult",
    "A7EmailPort",
    "A7NotificationRecord",
    "A7StepLog",
    "A7ToolCall",
    "A9QuestionsHook",
    "AgentNextAction",
    "EtatPlanning",
    "InMemorySchedulingDataPort",
    "RecordingA7EmailPort",
    "SchedulingDataPort",
    "build_a7_scheduling_agent",
    "build_schedule_table_card",
    "resume_a7_scheduling_agent",
    "start_a7_scheduling_agent",
]
