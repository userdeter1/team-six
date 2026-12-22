"""Tests complets de l'assistant A6 — Actions & Reprogrammation avec `interrupt()` (AI-07, #27).

Couvre tous les critères d'acceptation :
- Zéro écriture et zéro email avant clic explicite `Confirmer` sur `approval_card`.
- Paramètre manquant (ex. motif d'écartement, date absente, question manager) -> `MISSING_PARAMETER`
  avec question claire unique sans jamais inventer.
- Scénario vedette Mehdi (5 entretiens mardi après-midi) : les 5 entretiens apparaissent dans
  `approval_card`, puis sont mis à jour avec 5 emails Mailpit envoyés après `Command(resume=...)`.
- Refus sur `approval_card` (`approved=False`) : statut `ANNULEE`, zéro écriture, zéro email.
- Transfert propre vers A7 lorsque plusieurs entretiens doivent être replanifiés sans remplaçant.
- Reprise `Command(resume=...)` + persistance `action_en_attente` + idempotence + `audit_logs`
  (`via_ia=True`) sur PostgreSQL.
"""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import MemorySaver
from sqlmodel import Session, select

from recrutement_api.core.db import get_engine
from recrutement_api.modules.assistant.context import AgentUserContext, InternalRole
from recrutement_api.modules.assistant.graphs.reschedule_workflow import (
    InMemoryInterviewLookup,
    InterviewTarget,
    RecordingEmailDispatcher,
    build_a6_action_graph,
    resume_a6_action_workflow,
    start_a6_action_workflow,
)
from recrutement_api.modules.assistant.pending_actions import (
    ActionEnAttente,
    PendingActionConflictError,
    approve_pending_action,
)
from recrutement_api.modules.assistant.schemas import (
    ApprovalCardBlock,
    StatusAlertCardBlock,
)
from recrutement_api.modules.assistant.tools.adapters import InMemoryStubToolsAdapter
from recrutement_api.modules.audit.models import AuditLog


def _ctx(role: InternalRole, user_id: int = 200) -> AgentUserContext:
    return AgentUserContext(
        user_id=user_id,
        role=role,
        department_id=1,
        email=f"{role}-{user_id}@doxa.dz",
        jwt_or_session="test-jwt-token",
    )


def _mehdi_five_interviews() -> list[InterviewTarget]:
    """Les 5 entretiens mardi après-midi du scénario vedette de Mehdi."""
    candidates = [
        (501, 101, "Amina Boudiaf", "amina@example.dz", "mardi après-midi 13:30-14:15"),
        (502, 102, "Karim Mansouri", "karim@example.dz", "mardi après-midi 14:15-15:00"),
        (503, 103, "Lydia Khelifi", "lydia@example.dz", "mardi après-midi 15:00-15:45"),
        (504, 104, "Ines Ziane", "ines@example.dz", "mardi après-midi 15:45-16:30"),
        (505, 105, "Youssef Amrani", "youssef@example.dz", "mardi après-midi 16:30-17:15"),
    ]
    return [
        InterviewTarget(
            entretien_id=eid,
            candidature_id=cid,
            candidate_name=name,
            candidate_email=email,
            evaluateur_id=31,
            evaluateur_name="Mehdi Benali",
            slot_label=slot,
            offre_id=12,
        )
        for eid, cid, name, email, slot in candidates
    ]


# ---------------------------------------------------------------------------
# 1. Scénario vedette Mehdi (5 entretiens mardi après-midi) + interrupt()
# ---------------------------------------------------------------------------


def test_mehdi_scenario_five_interviews_pause_confirm_and_five_emails() -> None:
    lookup = InMemoryInterviewLookup(interviews=_mehdi_five_interviews())
    adapter = InMemoryStubToolsAdapter()
    emails = RecordingEmailDispatcher()
    graph = build_a6_action_graph(
        interview_lookup=lookup,
        tools_adapter=adapter,
        email_dispatcher=emails,
        checkpointer=MemorySaver(),
    )
    eval_interne = _ctx("evaluateur_interne", user_id=21)

    # Étape 1 : démarrage -> pause sur `interrupt()` avec `approval_card` listant les 5 entretiens
    paused = start_a6_action_workflow(
        graph,
        context=eval_interne,
        message=(
            "Mehdi se désiste en urgence pour mardi après-midi, "
            "déclare son indisponibilité car urgence familiale"
        ),
        offre_id=12,
    )

    assert paused.status == "AWAITING_APPROVAL"
    assert paused.action == "declarer_indisponibilite"
    assert paused.action_id is not None
    assert len(paused.notified_recipients) == 5

    # Zéro écriture et zéro email avant clic explicite `Confirmer`
    assert adapter.executed_actions == []
    assert emails.sent == []

    card = ApprovalCardBlock.model_validate(paused.ui_blocks[0])
    assert card.props.status == "EN_ATTENTE"
    assert len(card.props.notified_recipients) == 5
    for name in (
        "Amina Boudiaf",
        "Karim Mansouri",
        "Lydia Khelifi",
        "Ines Ziane",
        "Youssef Amrani",
    ):
        assert any(name in eff for eff in card.props.effects)

    # Étape 2 : confirmation humaine via `Command(resume={"approved": True})`
    resumed = resume_a6_action_workflow(
        graph,
        context=eval_interne,
        thread_id=paused.thread_id,
        approved=True,
        comment="Validé par l'évaluateur interne",
    )

    assert resumed.status == "OK"
    assert len(adapter.executed_actions) == 1
    assert adapter.executed_actions[0]["tool"] == "declare_unavailability"
    assert len(adapter.executed_actions[0]["entretien_ids"]) == 5

    # 5 emails Mailpit envoyés aux 5 candidats impactés
    assert len(emails.sent) == 5
    assert len(resumed.emails_sent) == 5
    assert {e.recipient_email for e in emails.sent} == {
        "amina@example.dz",
        "karim@example.dz",
        "lydia@example.dz",
        "ines@example.dz",
        "youssef@example.dz",
    }

    final_card = ApprovalCardBlock.model_validate(resumed.ui_blocks[0])
    assert final_card.props.status == "CONFIRMEE"


# ---------------------------------------------------------------------------
# 2. Refus sur `approval_card` -> zéro écriture, zéro email
# ---------------------------------------------------------------------------


def test_rejection_on_approval_card_performs_zero_writes_and_zero_emails() -> None:
    lookup = InMemoryInterviewLookup(interviews=_mehdi_five_interviews())
    adapter = InMemoryStubToolsAdapter()
    emails = RecordingEmailDispatcher()
    graph = build_a6_action_graph(
        interview_lookup=lookup,
        tools_adapter=adapter,
        email_dispatcher=emails,
        checkpointer=MemorySaver(),
    )
    eval_interne = _ctx("evaluateur_interne", user_id=22)

    paused = start_a6_action_workflow(
        graph,
        context=eval_interne,
        message="Annule les entretiens de Mehdi mardi après-midi pour cause d'urgence médicale",
    )
    assert paused.status == "AWAITING_APPROVAL"
    assert adapter.executed_actions == []
    assert emails.sent == []

    rejected = resume_a6_action_workflow(
        graph,
        context=eval_interne,
        thread_id=paused.thread_id,
        approved=False,
        comment="Finalement Mehdi reste disponible",
    )

    assert rejected.status == "OK"
    assert adapter.executed_actions == []
    assert emails.sent == []
    assert rejected.emails_sent == []
    final_card = ApprovalCardBlock.model_validate(rejected.ui_blocks[0])
    assert final_card.props.status == "ANNULEE"


# ---------------------------------------------------------------------------
# 3. Paramètres manquants (`MISSING_PARAMETER`) — zéro supposition silencieuse
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "message", "candidature_id", "expected_missing"),
    [
        # Motif obligatoire manquant pour écarter un candidat
        ("recruteur", "Écarter le candidat 101", 101, "motif"),
        # Question manquante pour demander l'avis du manager
        ("recruteur", "Demander l'avis du manager sur le candidat 101", 101, "question"),
        # Date manquante pour déclarer une indisponibilité
        ("evaluateur", "Je suis indisponible car réunion client", None, "date"),
    ],
)
def test_missing_required_parameter_asks_clear_question_without_inventing(
    role: InternalRole,
    message: str,
    candidature_id: int | None,
    expected_missing: str,
) -> None:
    adapter = InMemoryStubToolsAdapter()
    emails = RecordingEmailDispatcher()
    graph = build_a6_action_graph(
        tools_adapter=adapter,
        email_dispatcher=emails,
        checkpointer=MemorySaver(),
    )

    res = start_a6_action_workflow(
        graph,
        context=_ctx(role),
        message=message,
        candidature_id=candidature_id,
    )

    assert res.status == "MISSING_PARAMETER"
    assert expected_missing in res.missing_parameters
    assert adapter.executed_actions == []
    assert emails.sent == []
    alert = StatusAlertCardBlock.model_validate(res.ui_blocks[0])
    assert alert.props.code == "MISSING_PARAMETER"
    assert expected_missing in alert.props.missing_parameters


# ---------------------------------------------------------------------------
# 4. Transfert vers l'agent A7 si plusieurs entretiens à replanifier sans remplaçant
# ---------------------------------------------------------------------------


def test_multiple_interviews_reschedule_without_replacement_transfers_to_a7() -> None:
    lookup = InMemoryInterviewLookup(interviews=_mehdi_five_interviews())
    adapter = InMemoryStubToolsAdapter()
    emails = RecordingEmailDispatcher()
    graph = build_a6_action_graph(
        interview_lookup=lookup,
        tools_adapter=adapter,
        email_dispatcher=emails,
        checkpointer=MemorySaver(),
    )

    res = start_a6_action_workflow(
        graph,
        context=_ctx("evaluateur_interne", user_id=23),
        message="Reprogrammer les entretiens de Mehdi mardi après-midi sans remplaçant",
    )

    assert res.transfer_to_a7 is True
    assert adapter.executed_actions == []
    assert emails.sent == []
    alert = StatusAlertCardBlock.model_validate(res.ui_blocks[0])
    assert alert.props.code == "ESCALATED"


# ---------------------------------------------------------------------------
# 5. RBAC `d0` : bloque les rôles non autorisés (Manager, DRH, mauvais rôle)
# ---------------------------------------------------------------------------


def test_d0_blocks_unauthorized_roles_with_zero_writes() -> None:
    adapter = InMemoryStubToolsAdapter()
    graph = build_a6_action_graph(tools_adapter=adapter, checkpointer=MemorySaver())

    res_manager = start_a6_action_workflow(
        graph,
        context=_ctx("manager", user_id=40),
        message="Écarter le candidat 101 pour manque d'expérience",
        candidature_id=101,
    )
    assert res_manager.status == "FORBIDDEN"
    assert adapter.executed_actions == []

    res_eval = start_a6_action_workflow(
        graph,
        context=_ctx("evaluateur", user_id=41),
        message="Écarter le candidat 101 pour manque d'expérience",
        candidature_id=101,
    )
    assert res_eval.status == "FORBIDDEN"
    assert adapter.executed_actions == []


# ---------------------------------------------------------------------------
# 6. Intégration PostgreSQL : `action_en_attente` + idempotence + `audit_logs` `via_ia=True`
# ---------------------------------------------------------------------------


def test_a6_interrupt_persists_pending_action_enforces_idempotence_and_audits_via_ia() -> None:
    adapter = InMemoryStubToolsAdapter()
    emails = RecordingEmailDispatcher()
    recruteur = _ctx("recruteur", user_id=601)

    with Session(get_engine()) as session:
        graph = build_a6_action_graph(
            session=session,
            tools_adapter=adapter,
            email_dispatcher=emails,
            checkpointer=MemorySaver(),
        )

        # Pause sur `interrupt()` -> `action_en_attente` créée en base avec statut EN_ATTENTE
        paused = start_a6_action_workflow(
            graph,
            context=recruteur,
            message="Écarter le candidat 101 pour absence de pratique Power BI en production",
            candidature_id=101,
        )
        assert paused.status == "AWAITING_APPROVAL"
        assert paused.action_id is not None

        pending_row = session.get(ActionEnAttente, paused.action_id)
        assert pending_row is not None
        assert pending_row.statut == "EN_ATTENTE"
        assert adapter.executed_actions == []
        assert emails.sent == []

        # Confirmation via `Command(resume={"approved": True})` -> CONFIRMEE + audit via_ia=True
        resumed = resume_a6_action_workflow(
            graph,
            context=recruteur,
            thread_id=paused.thread_id,
            approved=True,
        )
        assert resumed.status == "OK"
        assert len(adapter.executed_actions) == 1
        assert len(emails.sent) == 1

        refreshed = session.get(ActionEnAttente, paused.action_id)
        assert refreshed is not None
        assert refreshed.statut == "CONFIRMEE"

        audit_row = session.exec(
            select(AuditLog)
            .where(AuditLog.actor_id == recruteur.user_id)
            .where(AuditLog.action == "ai_action:transition_candidate")
            .order_by(AuditLog.id.desc())  # type: ignore[union-attr]
        ).first()
        assert audit_row is not None
        assert audit_row.via_ia is True

        # Idempotence : une 2ème tentative d'approbation de la même action échoue en 409
        with pytest.raises(PendingActionConflictError) as exc_info:
            approve_pending_action(
                session,
                context=recruteur,
                action_id=paused.action_id,
                adapter=adapter,
            )
        assert exc_info.value.current_status == "CONFIRMEE"
        assert len(adapter.executed_actions) == 1
