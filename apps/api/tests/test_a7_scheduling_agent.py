"""Tests complets de l'Agent A7 & du solveur `draft_schedule` (AI-08, #28).

Couvre tous les critères d'acceptation :
1. Solveur déterministe `draft_schedule` : zéro chevauchement (RG-20), 2 à 4 plages Option B
   par entretien, préférences candidats, niveau évaluateur >= 4 (RG-19), exclusion.
2. Agent borné strictement (`MAX_TOOL_CALLS = 8` / `recursion_limit`), boucle en lecture seule.
3. Les 4 scénarios clés :
   - (1) Nominal : `interrupt()` -> validation -> `propose_schedule` + emails + questions A9
   - (2) Évaluateur indisponible -> boucle d'alternative trouvant un remplaçant disponible
   - (3) Compétence sans évaluateur -> `ESCALATED` + `status_alert_card` + `run_log_drawer`
   - (4) Désistement Mehdi (`exclus=[mehdi_id]`) -> remplaçant sur le même créneau si libre
4. Refus humain (`approved=False`) : zéro écriture, zéro email, zéro questions A9.
5. Intégration PostgreSQL `action_en_attente` + `audit_logs` (`via_ia=True`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from langgraph.checkpoint.memory import MemorySaver
from sqlmodel import Session, select

from recrutement_api.core.db import get_engine
from recrutement_api.modules.assistant.context import AgentUserContext, InternalRole
from recrutement_api.modules.assistant.graphs.scheduling_agent import (
    A7_READ_ONLY_TOOLS,
    MAX_TOOL_CALLS,
    A7ToolCall,
    EtatPlanning,
    InMemorySchedulingDataPort,
    RecordingA7EmailPort,
    build_a7_scheduling_agent,
    resume_a7_scheduling_agent,
    start_a7_scheduling_agent,
)
from recrutement_api.modules.assistant.pending_actions import ActionEnAttente
from recrutement_api.modules.assistant.scheduling.solver import (
    CandidateSpec,
    EvaluatorSpec,
    SkillCriterion,
    TimeSlot,
    draft_schedule,
    verify_zero_overlaps,
)
from recrutement_api.modules.assistant.schemas import (
    ApprovalCardBlock,
    InterviewQuestionsCardBlock,
    RunLogDrawerBlock,
    ScheduleTableCardBlock,
    StatusAlertCardBlock,
)
from recrutement_api.modules.assistant.tools.adapters import InMemoryStubToolsAdapter
from recrutement_api.modules.audit.models import AuditLog


def _ctx(role: InternalRole = "evaluateur_interne", user_id: int = 801) -> AgentUserContext:
    return AgentUserContext(
        user_id=user_id,
        role=role,
        department_id=1,
        email=f"{role}-{user_id}@doxa.dz",
        jwt_or_session="test-jwt-token",
    )


def _slot(day: int, hour: int, duration_minutes: int = 45) -> TimeSlot:
    start = datetime(2026, 12, day, hour, 0, tzinfo=UTC)
    return TimeSlot(start_at=start, end_at=start + timedelta(minutes=duration_minutes))


def _window(day: int, start_hour: int, end_hour: int) -> TimeSlot:
    return TimeSlot(
        start_at=datetime(2026, 12, day, start_hour, 0, tzinfo=UTC),
        end_at=datetime(2026, 12, day, end_hour, 0, tzinfo=UTC),
    )


# ---------------------------------------------------------------------------
# 1. Tests unitaires dédiés du solveur déterministe `draft_schedule`
# ---------------------------------------------------------------------------


def test_draft_schedule_guarantees_zero_overlaps_option_b_and_preferences() -> None:
    skills = [
        SkillCriterion(critere_id=1, libelle="Power BI", competence_id=10, niveau_requis=4),
        SkillCriterion(critere_id=2, libelle="SQL Bancaire", competence_id=11, niveau_requis=4),
    ]
    sarah_pref = _window(24, 9, 12)  # Jeudi matin
    candidates = [
        CandidateSpec(
            candidature_id=101,
            candidate_label="Amina Boudiaf",
            candidate_email="amina@example.dz",
        ),
        CandidateSpec(
            candidature_id=102,
            candidate_label="Sarah Benmansour",
            candidate_email="sarah@example.dz",
            preferred_slots=[sarah_pref],
        ),
    ]
    evaluators = [
        EvaluatorSpec(
            user_id=31,
            nom="Karim Tech",
            competences={10: 5, 11: 4},
            availability=[_window(22, 9, 12), _window(24, 9, 12)],
        ),
    ]

    result = draft_schedule(criteres=skills, candidats=candidates, evaluators=evaluators)

    assert result.is_complete is True
    assert len(result.entries) == 2
    assert verify_zero_overlaps(result.entries) == []

    for entry in result.entries:
        assert 2 <= len(entry.proposed_slots) <= 4
        assert entry.evaluator_ids == [31]

    # Sarah reçoit bien un créneau principal dans sa préférence (jeudi matin)
    sarah_entry = next(e for e in result.entries if e.candidature_id == 102)
    assert sarah_entry.proposed_slots[0].start_at.day == 24
    assert 9 <= sarah_entry.proposed_slots[0].start_at.hour < 12


def test_draft_schedule_detects_uncovered_skill_and_respects_level_four() -> None:
    skills = [
        SkillCriterion(critere_id=1, libelle="Rust embarqué", competence_id=99, niveau_requis=4)
    ]
    candidates = [CandidateSpec(candidature_id=101, candidate_label="Amina Boudiaf")]
    # Évaluateur de niveau 3 seulement -> inéligible selon RG-19
    evaluators = [
        EvaluatorSpec(
            user_id=31,
            nom="Junior Eval",
            competences={99: 3},
            availability=[_window(22, 9, 12)],
        )
    ]

    result = draft_schedule(criteres=skills, candidats=candidates, evaluators=evaluators)
    assert result.is_complete is False
    assert len(result.uncovered_skills) == 1
    assert result.uncovered_skills[0].competence_id == 99


# ---------------------------------------------------------------------------
# 2. Cas 1 (Nominal) : interrupt() -> confirmation -> propose_schedule + Mailpit + A9
# ---------------------------------------------------------------------------


def test_a7_nominal_flow_interrupt_confirm_emails_and_a9_questions() -> None:
    skills = [SkillCriterion(critere_id=1, libelle="Power BI", competence_id=10, niveau_requis=4)]
    candidates = [
        CandidateSpec(
            candidature_id=101, candidate_label="Amina Boudiaf", candidate_email="amina@example.dz"
        ),
        CandidateSpec(
            candidature_id=102, candidate_label="Karim Mansouri", candidate_email="karim@example.dz"
        ),
    ]
    data_port = InMemorySchedulingDataPort(
        skills_by_offre={12: skills},
        candidates_by_offre={12: candidates},
        evaluators_pool=[
            EvaluatorSpec(
                user_id=31,
                nom="Nadia Data",
                email="nadia@doxa.dz",
                competences={10: 5},
            )
        ],
        availability_by_user={31: [_window(22, 9, 13), _window(23, 9, 12)]},
    )
    adapter = InMemoryStubToolsAdapter()
    email_port = RecordingA7EmailPort()
    agent = build_a7_scheduling_agent(
        data_port=data_port,
        tools_adapter=adapter,
        email_port=email_port,
        checkpointer=MemorySaver(),
    )
    ctx = _ctx("evaluateur_interne", user_id=801)

    # Phase 1 : l'agent explore (lecture seule) puis s'arrête sur `interrupt()`
    paused = start_a7_scheduling_agent(
        agent,
        context=ctx,
        offre_id=12,
        offre_title="Data Analyst Banque",
    )

    assert paused.status == "AWAITING_APPROVAL"
    assert paused.action_id is not None
    assert 0 < paused.tool_calls_used <= MAX_TOOL_CALLS
    assert len(paused.entries) == 2
    assert all(name in A7_READ_ONLY_TOOLS for name, _ in data_port.tool_invocations)

    # Zéro écriture, zéro email, zéro questions A9 avant clic Confirmer !
    assert adapter.executed_actions == []
    assert email_port.sent == []
    assert paused.generated_questions_count == 0

    # Validation des blocs UI retournés sur `interrupt()`
    table_card = ScheduleTableCardBlock.model_validate(paused.ui_blocks[0])
    approval_card = ApprovalCardBlock.model_validate(paused.ui_blocks[1])
    drawer = RunLogDrawerBlock.model_validate(paused.ui_blocks[2])
    assert len(table_card.props.entries) == 2
    assert approval_card.props.status == "EN_ATTENTE"
    assert drawer.props.assistant == "A7"

    # Phase 2 : confirmation humaine -> `propose_schedule` + emails + questions A9
    confirmed = resume_a7_scheduling_agent(
        agent,
        context=ctx,
        offre_id=12,
        thread_id=paused.thread_id,
        approved=True,
    )

    assert confirmed.status == "OK"
    assert len(adapter.executed_actions) == 1
    assert adapter.executed_actions[0]["tool"] == "propose_schedule"
    # 2 entretiens x (1 candidat + 1 évaluateur) = 4 emails Mailpit
    assert len(email_port.sent) == 4
    assert len(confirmed.emails_sent) == 4
    # 2 fiches de questions A9 générées post-validation
    assert confirmed.generated_questions_count == 2
    q_cards = [b for b in confirmed.ui_blocks if b.get("type") == "interview_questions_card"]
    assert len(q_cards) == 2
    InterviewQuestionsCardBlock.model_validate(q_cards[0])


# ---------------------------------------------------------------------------
# 3. Cas 2 (Évaluateur indisponible) : boucle d'alternative trouvant un remplaçant
# ---------------------------------------------------------------------------


def test_a7_unavailable_evaluator_triggers_alternative_search_and_succeeds() -> None:
    skills = [SkillCriterion(critere_id=1, libelle="SQL", competence_id=10, niveau_requis=4)]
    candidates = [
        CandidateSpec(
            candidature_id=101, candidate_label="Amina Boudiaf", candidate_email="amina@example.dz"
        )
    ]

    # Évaluateur #31 est compétent mais a 0 disponibilité ; #32 est libre !
    # Pour tester la vraie boucle d'alternative, `find_evaluators` retourne d'abord #31 seul,
    # puis #32 dès que #31 est ajouté à `exclure`.
    class _StagedLookupPort(InMemorySchedulingDataPort):
        def find_evaluators(
            self,
            *,
            competence_ids: list[int],
            exclure: list[int],
        ) -> list[EvaluatorSpec]:
            self.tool_invocations.append(
                ("find_evaluators", {"competence_ids": competence_ids, "exclure": exclure})
            )
            if 31 not in exclure:
                return [EvaluatorSpec(user_id=31, nom="Mehdi Occupé", competences={10: 5})]
            return [
                EvaluatorSpec(
                    user_id=32, nom="Samir Remplaçant", email="samir@doxa.dz", competences={10: 5}
                )
            ]

    data_port = _StagedLookupPort(
        skills_by_offre={12: skills},
        candidates_by_offre={12: candidates},
        availability_by_user={
            31: [],  # Indisponible -> provoque conflit EVALUATOR_UNAVAILABLE dans `ds`
            32: [_window(22, 14, 17)],  # Remplaçant libre -> résout le planning
        },
    )
    agent = build_a7_scheduling_agent(data_port=data_port, checkpointer=MemorySaver())

    paused = start_a7_scheduling_agent(agent, context=_ctx(), offre_id=12)

    assert paused.status == "AWAITING_APPROVAL"
    assert paused.tool_calls_used <= MAX_TOOL_CALLS
    assert paused.entries[0].evaluator_ids == [32]
    assert paused.entries[0].evaluator_names == ["Samir Remplaçant"]
    # Vérifie que `find_evaluators` a bien été rappelé avec `exclure=[31]`
    find_calls = [args for name, args in data_port.tool_invocations if name == "find_evaluators"]
    assert len(find_calls) == 2
    assert 31 in find_calls[1]["exclure"]


# ---------------------------------------------------------------------------
# 4. Cas 3 (Compétence sans évaluateur) -> ESCALATED avec `run_log_drawer`
# ---------------------------------------------------------------------------


def test_a7_uncovered_skill_escalates_with_full_trace() -> None:
    skills = [
        SkillCriterion(critere_id=1, libelle="Cobol Mainframe", competence_id=77, niveau_requis=4)
    ]
    candidates = [CandidateSpec(candidature_id=101, candidate_label="Amina Boudiaf")]
    data_port = InMemorySchedulingDataPort(
        skills_by_offre={12: skills},
        candidates_by_offre={12: candidates},
        evaluators_pool=[],  # Aucun évaluateur compétent
    )
    adapter = InMemoryStubToolsAdapter()
    email_port = RecordingA7EmailPort()
    agent = build_a7_scheduling_agent(
        data_port=data_port,
        tools_adapter=adapter,
        email_port=email_port,
        checkpointer=MemorySaver(),
    )

    res = start_a7_scheduling_agent(agent, context=_ctx(), offre_id=12)

    assert res.status == "ESCALATED"
    assert adapter.executed_actions == []
    assert email_port.sent == []
    alert = StatusAlertCardBlock.model_validate(res.ui_blocks[0])
    assert alert.props.code == "ESCALATED"
    drawer_blocks = [b for b in res.ui_blocks if b.get("type") == "run_log_drawer"]
    assert len(drawer_blocks) == 1
    drawer = RunLogDrawerBlock.model_validate(drawer_blocks[0])
    assert len(drawer.props.steps) >= 3


# ---------------------------------------------------------------------------
# 5. Cas 4 (Désistement Mehdi `exclus=[mehdi_id]`) -> remplaçant sur même créneau
# ---------------------------------------------------------------------------


def test_a7_mehdi_withdrawal_excludes_mehdi_and_preserves_candidate_slot() -> None:
    mehdi_id = 31
    existing_slot = _slot(23, 14, 45)
    skills = [SkillCriterion(critere_id=1, libelle="Power BI", competence_id=10, niveau_requis=4)]
    candidates = [
        CandidateSpec(
            candidature_id=101,
            candidate_label="Amina Boudiaf",
            candidate_email="amina@example.dz",
            existing_slot=existing_slot,
        )
    ]
    data_port = InMemorySchedulingDataPort(
        skills_by_offre={12: skills},
        candidates_by_offre={12: candidates},
        evaluators_pool=[
            EvaluatorSpec(user_id=mehdi_id, nom="Mehdi Benali", competences={10: 5}),
            EvaluatorSpec(user_id=32, nom="Nadia Remplaçante", competences={10: 5}),
        ],
        availability_by_user={
            mehdi_id: [_window(23, 13, 17)],
            32: [_window(23, 13, 17)],
        },
    )
    agent = build_a7_scheduling_agent(data_port=data_port, checkpointer=MemorySaver())

    paused = start_a7_scheduling_agent(
        agent,
        context=_ctx(),
        offre_id=12,
        exclus=[mehdi_id],
        candidats_override=candidates,
    )

    assert paused.status == "AWAITING_APPROVAL"
    assert len(paused.entries) == 1
    entry = paused.entries[0]
    assert mehdi_id not in entry.evaluator_ids
    assert entry.evaluator_ids == [32]
    # Le créneau initial de la candidate est conservé en 1ère position !
    assert entry.preserved_existing_slot is True
    assert entry.proposed_slots[0].start_at == existing_slot.start_at


# ---------------------------------------------------------------------------
# 6. Budget strict 8 appels, garde-fou lecture seule, refus & PostgreSQL audit
# ---------------------------------------------------------------------------


def test_a7_enforces_max_8_tool_calls_and_blocks_write_tools_in_loop() -> None:
    skills = [SkillCriterion(critere_id=1, libelle="SQL", competence_id=10)]
    candidates = [CandidateSpec(candidature_id=101, candidate_label="Amina")]
    data_port = InMemorySchedulingDataPort(
        skills_by_offre={12: skills},
        candidates_by_offre={12: candidates},
        evaluators_pool=[EvaluatorSpec(user_id=31, nom="Eval", competences={10: 5})],
    )

    # Décideur malicieux tentant d'appeler un outil d'écriture dans la boucle
    def _rogue_write_decider(state: EtatPlanning) -> tuple[str, A7ToolCall | None, str | None]:
        return ("tool_call", A7ToolCall(tool_name="propose_schedule", args={}), None)

    agent_write = build_a7_scheduling_agent(
        data_port=data_port,
        decision_fn=_rogue_write_decider,  # type: ignore[arg-type]
        checkpointer=MemorySaver(),
    )
    res_write = start_a7_scheduling_agent(agent_write, context=_ctx(), offre_id=12)
    assert res_write.status == "ESCALATED"
    assert "lecture seule" in res_write.message.lower()

    # Décideur bouclant indéfiniment sur un outil lecture -> stoppé à MAX_TOOL_CALLS = 8
    def _looping_read_decider(state: EtatPlanning) -> tuple[str, A7ToolCall | None, str | None]:
        return (
            "tool_call",
            A7ToolCall(tool_name="find_evaluators", args={"competence_ids": [10], "exclure": []}),
            None,
        )

    agent_budget = build_a7_scheduling_agent(
        data_port=data_port,
        decision_fn=_looping_read_decider,  # type: ignore[arg-type]
        checkpointer=MemorySaver(),
    )
    res_budget = start_a7_scheduling_agent(agent_budget, context=_ctx(), offre_id=12)
    assert res_budget.status == "ESCALATED"
    assert res_budget.tool_calls_used == MAX_TOOL_CALLS


def test_a7_rejection_and_postgres_pending_action_audit_via_ia() -> None:
    skills = [SkillCriterion(critere_id=1, libelle="Power BI", competence_id=10)]
    candidates = [
        CandidateSpec(
            candidature_id=101, candidate_label="Amina Boudiaf", candidate_email="amina@example.dz"
        )
    ]
    data_port = InMemorySchedulingDataPort(
        skills_by_offre={12: skills},
        candidates_by_offre={12: candidates},
        evaluators_pool=[EvaluatorSpec(user_id=31, nom="Nadia", competences={10: 5})],
        availability_by_user={31: [_window(22, 9, 13)]},
    )
    ctx = _ctx("evaluateur_interne", user_id=809)

    with Session(get_engine()) as session:
        # 1) Refus -> ANNULEE, zéro écriture, zéro email, zéro A9
        adapter_rej = InMemoryStubToolsAdapter()
        emails_rej = RecordingA7EmailPort()
        agent_rej = build_a7_scheduling_agent(
            data_port=data_port,
            session=session,
            tools_adapter=adapter_rej,
            email_port=emails_rej,
            checkpointer=MemorySaver(),
        )
        p_rej = start_a7_scheduling_agent(agent_rej, context=ctx, offre_id=12)
        assert p_rej.action_id is not None
        res_rej = resume_a7_scheduling_agent(
            agent_rej, context=ctx, offre_id=12, thread_id=p_rej.thread_id, approved=False
        )
        assert res_rej.status == "OK"
        assert adapter_rej.executed_actions == []
        assert emails_rej.sent == []
        assert res_rej.generated_questions_count == 0
        row_rej = session.get(ActionEnAttente, p_rej.action_id)
        assert row_rej is not None
        assert row_rej.statut == "ANNULEE"

        # 2) Confirmation -> CONFIRMEE + audit_logs via_ia=True
        adapter_ok = InMemoryStubToolsAdapter()
        emails_ok = RecordingA7EmailPort()
        agent_ok = build_a7_scheduling_agent(
            data_port=data_port,
            session=session,
            tools_adapter=adapter_ok,
            email_port=emails_ok,
            checkpointer=MemorySaver(),
        )
        p_ok = start_a7_scheduling_agent(agent_ok, context=ctx, offre_id=12)
        assert p_ok.action_id is not None
        res_ok = resume_a7_scheduling_agent(
            agent_ok, context=ctx, offre_id=12, thread_id=p_ok.thread_id, approved=True
        )
        assert res_ok.status == "OK"
        assert res_ok.generated_questions_count == 1
        row_ok = session.get(ActionEnAttente, p_ok.action_id)
        assert row_ok is not None
        assert row_ok.statut == "CONFIRMEE"
        audit = session.exec(
            select(AuditLog)
            .where(AuditLog.actor_id == ctx.user_id)
            .where(AuditLog.action == "ai_action:propose_schedule")
            .order_by(AuditLog.id.desc())  # type: ignore[union-attr]
        ).first()
        assert audit is not None
        assert audit.via_ia is True
