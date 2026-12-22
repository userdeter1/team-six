"""Tests complets de la couche outils LangChain & `action_en_attente` (AI-05, #25).

Couvre tous les critères d'acceptation :
- Liste blanche `ROLE_TOOLS[role]` bloquant tout outil hors liste
- Séparation stricte Lecture (L) vs Action (A) : aucun `act_tools` dans `get_read_tools_for_role`,
  et appel direct d'un outil Type A bloqué par `CONFIRMATION_REQUIRED`
- Validation Pydantic stricte des paramètres et erreurs toujours structurées (zéro stacktrace brute)
- Cycle de vie `action_en_attente` : confirmation (usage unique + `audit_logs` `via_ia=True`),
  2ᵉ confirmation bloquée (409), refus (zéro écriture), expiration > 15 min (409),
  tentative par un autre utilisateur (403), re-vérification RBAC au moment de l'approbation (403)
- Intégration HTTP `POST /api/assistant/actions/{id}/approve`
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableConfig
from pydantic import ValidationError
from sqlmodel import Session, select

from recrutement_api.core.config import get_settings
from recrutement_api.core.db import get_engine
from recrutement_api.modules.assistant.context import (
    CONFIGURABLE_CONTEXT_KEY,
    ROLE_TOOLS,
    AgentUserContext,
    AssistantPermissionError,
    resolve_jwt_secret,
)
from recrutement_api.modules.assistant.pending_actions import (
    PENDING_ACTION_TTL,
    ActionEnAttente,
    PendingActionConflictError,
    PendingActionForbiddenError,
    approve_pending_action,
    create_pending_action,
    reject_pending_action,
)
from recrutement_api.modules.assistant.tools import (
    ACT_TOOLS_BY_NAME,
    READ_TOOLS_BY_NAME,
    InMemoryStubToolsAdapter,
    assert_tool_in_role_allowlist,
    cancel_interview,
    find_evaluators,
    get_availability,
    get_candidate_constraints,
    get_criteria,
    get_evaluations,
    get_my_interview,
    get_read_tools_for_role,
    get_skills_to_assess,
    list_candidates,
    list_interviews,
    propose_schedule,
    request_manager_opinion,
    reschedule_interview,
    save_interview_questions,
    search_documents,
    transition_candidate,
)
from recrutement_api.modules.assistant.tools.adapters import CONFIGURABLE_ADAPTER_KEY
from recrutement_api.modules.audit.models import AuditLog


def _ctx(role: Any, user_id: int = 10) -> AgentUserContext:
    return AgentUserContext(
        user_id=user_id,
        role=role,
        department_id=1,
        email=f"{role}-{user_id}@doxa.dz",
        jwt_or_session="test-jwt-token",
    )


def _config(
    context: AgentUserContext,
    adapter: InMemoryStubToolsAdapter | None = None,
) -> RunnableConfig:
    configurable: dict[str, Any] = {
        "thread_id": uuid4().hex,
        CONFIGURABLE_CONTEXT_KEY: context,
    }
    if adapter is not None:
        configurable[CONFIGURABLE_ADAPTER_KEY] = adapter
    return {"configurable": configurable}


# ---------------------------------------------------------------------------
# 1. Liste blanche RBAC & séparation stricte L vs A
# ---------------------------------------------------------------------------


def test_role_allowlist_blocks_unauthorized_tools() -> None:
    manager_ctx = _ctx("manager", user_id=2)
    evaluateur_ctx = _ctx("evaluateur", user_id=5)

    with pytest.raises(AssistantPermissionError):
        assert_tool_in_role_allowlist(manager_ctx, "transition_candidate")

    with pytest.raises(AssistantPermissionError):
        assert_tool_in_role_allowlist(evaluateur_ctx, "propose_schedule")

    with pytest.raises(AssistantPermissionError):
        assert_tool_in_role_allowlist(manager_ctx, "non_existent_tool")

    # Autorisé pour recruteur
    recruteur_ctx = _ctx("recruteur", user_id=3)
    spec = assert_tool_in_role_allowlist(recruteur_ctx, "transition_candidate", expected_mode="A")
    assert spec.mode == "A"


def test_get_read_tools_for_role_never_exposes_act_tools() -> None:
    act_names = set(ACT_TOOLS_BY_NAME.keys())
    for role in ("manager", "drh", "recruteur", "evaluateur_interne", "evaluateur"):
        read_tools = get_read_tools_for_role(role)
        returned_names = {t.name for t in read_tools}
        assert returned_names.isdisjoint(act_names), (
            f"Des outils d'action ont fuité dans get_read_tools_for_role('{role}')"
        )
        assert returned_names.issubset(ROLE_TOOLS[role])


def test_direct_invocation_of_act_tools_is_blocked_without_confirmation() -> None:
    adapter = InMemoryStubToolsAdapter()
    recruteur_ctx = _ctx("recruteur", user_id=3)
    eval_interne_ctx = _ctx("evaluateur_interne", user_id=4)

    res1 = transition_candidate.invoke(
        {"candidature_id": 101, "vers": "ENTRETIEN", "motif": "Profil solide"},
        config=_config(recruteur_ctx, adapter),
    )
    assert res1["ok"] is False
    assert res1["error"]["code"] == "CONFIRMATION_REQUIRED"

    res2 = cancel_interview.invoke(
        {"entretien_id": 501, "motif": "Évaluateur indisponible"},
        config=_config(eval_interne_ctx, adapter),
    )
    assert res2["ok"] is False
    assert res2["error"]["code"] == "CONFIRMATION_REQUIRED"

    res3 = request_manager_opinion.invoke(
        {"candidature_ids": [101], "question": "Validez-vous ce profil ?"},
        config=_config(recruteur_ctx, adapter),
    )
    assert res3["ok"] is False
    assert res3["error"]["code"] == "CONFIRMATION_REQUIRED"

    res4 = propose_schedule.invoke(
        {"planning": [{"candidature_id": 101, "creneau": "2026-12-22T10:00:00Z"}]},
        config=_config(eval_interne_ctx, adapter),
    )
    assert res4["ok"] is False
    assert res4["error"]["code"] == "CONFIRMATION_REQUIRED"

    res5 = reschedule_interview.invoke(
        {"entretien_id": 501, "nouveau_creneau": "2026-12-23T14:00:00Z", "motif": "Conflit"},
        config=_config(eval_interne_ctx, adapter),
    )
    assert res5["ok"] is False
    assert res5["error"]["code"] == "CONFIRMATION_REQUIRED"

    res6 = save_interview_questions.invoke(
        {"entretien_id": 501, "questions": [{"critere": "SQL", "question": "Window functions?"}]},
        config=_config(eval_interne_ctx, adapter),
    )
    assert res6["ok"] is False
    assert res6["error"]["code"] == "CONFIRMATION_REQUIRED"

    assert adapter.executed_actions == []


# ---------------------------------------------------------------------------
# 2. Outils de Lecture (Type L) & erreurs structurées (zéro stacktrace brute)
# ---------------------------------------------------------------------------


def test_all_ten_read_tools_work_for_authorized_roles() -> None:
    adapter = InMemoryStubToolsAdapter()
    recruteur = _ctx("recruteur", user_id=3)
    eval_interne = _ctx("evaluateur_interne", user_id=4)
    evaluateur = _ctx("evaluateur", user_id=5)

    assert len(READ_TOOLS_BY_NAME) == 10

    assert get_criteria.invoke({"offre_id": 12}, config=_config(recruteur, adapter))["ok"] is True
    assert (
        get_skills_to_assess.invoke({"offre_id": 12}, config=_config(eval_interne, adapter))["ok"]
        is True
    )
    assert (
        list_candidates.invoke(
            {"offre_id": 12, "statut": "PRESELECTIONNEE", "page": 1},
            config=_config(recruteur, adapter),
        )["ok"]
        is True
    )
    assert (
        find_evaluators.invoke(
            {"competence_ids": [1], "exclure": [31]},
            config=_config(eval_interne, adapter),
        )["data"]["evaluateurs"][0]["user_id"]
        == 32
    )
    assert (
        get_availability.invoke(
            {"user_ids": [31, 32], "periode": "2026-12-22/2026-12-26"},
            config=_config(eval_interne, adapter),
        )["ok"]
        is True
    )
    assert (
        get_candidate_constraints.invoke(
            {"candidature_id": 101},
            config=_config(eval_interne, adapter),
        )["ok"]
        is True
    )
    assert (
        list_interviews.invoke(
            {"offre_id": 12},
            config=_config(eval_interne, adapter),
        )["ok"]
        is True
    )
    assert (
        get_my_interview.invoke(
            {"entretien_id": 501},
            config=_config(evaluateur, adapter),
        )["ok"]
        is True
    )
    assert (
        search_documents.invoke(
            {"requete": "Power BI banque", "offre_id": 12},
            config=_config(recruteur, adapter),
        )["ok"]
        is True
    )
    assert (
        get_evaluations.invoke({"offre_id": 12}, config=_config(recruteur, adapter))["ok"] is True
    )


def test_read_tool_blocks_unauthorized_role_with_structured_error() -> None:
    adapter = InMemoryStubToolsAdapter()
    evaluateur = _ctx("evaluateur", user_id=5)

    res = get_criteria.invoke({"offre_id": 12}, config=_config(evaluateur, adapter))
    assert res["ok"] is False
    assert res["error"]["code"] == "FORBIDDEN"
    assert "Traceback" not in res["error"]["message"]


def test_tool_internal_exception_returns_structured_error_without_stacktrace() -> None:
    adapter = InMemoryStubToolsAdapter(fail_on_tool="get_criteria")
    recruteur = _ctx("recruteur", user_id=3)

    res = get_criteria.invoke({"offre_id": 12}, config=_config(recruteur, adapter))
    assert res["ok"] is False
    assert res["error"]["code"] == "INTERNAL_TOOL_ERROR"
    assert "Traceback" not in res["error"]["message"]
    assert "RuntimeError" not in res["error"]["message"]


def test_pydantic_validation_rejects_invalid_tool_params() -> None:
    recruteur = _ctx("recruteur", user_id=3)
    with pytest.raises(ValidationError):
        get_criteria.invoke({"offre_id": -5}, config=_config(recruteur))

    with pytest.raises(ValidationError):
        reschedule_interview.invoke(
            {"entretien_id": 501, "motif": "Changement"},
            config=_config(_ctx("evaluateur_interne", user_id=4)),
        )


# ---------------------------------------------------------------------------
# 3. Persistance `action_en_attente` : idempotence, expiration, refus, 403, audit
# ---------------------------------------------------------------------------


def test_pending_action_approve_idempotence_and_audit_via_ia() -> None:
    adapter = InMemoryStubToolsAdapter()
    recruteur = _ctx("recruteur", user_id=301)

    with Session(get_engine()) as session:
        action = create_pending_action(
            session,
            context=recruteur,
            thread_id=uuid4().hex,
            tool_name="transition_candidate",
            parametres={"candidature_id": 101, "vers": "ENTRETIEN", "motif": "CV conforme"},
            effets={"statut_avant": "PRESELECTIONNEE", "statut_apres": "ENTRETIEN"},
        )
        assert action.statut == "EN_ATTENTE"

        # 1ère confirmation -> succès + écriture métier + audit via_ia=True
        result = approve_pending_action(
            session,
            context=recruteur,
            action_id=action.id,
            adapter=adapter,
        )
        assert result.action.statut == "CONFIRMEE"
        assert result.action.executed_at is not None
        assert result.tool_result["ok"] is True
        assert len(adapter.executed_actions) == 1

        audit_row = session.exec(select(AuditLog).where(AuditLog.id == result.audit_log_id)).first()
        assert audit_row is not None
        assert audit_row.via_ia is True
        assert audit_row.action == "ai_action:transition_candidate"
        assert audit_row.actor_id == recruteur.user_id

        # 2ème confirmation -> bloquée (idempotence / 409) et aucune 2ème exécution
        with pytest.raises(PendingActionConflictError) as exc_info:
            approve_pending_action(
                session,
                context=recruteur,
                action_id=action.id,
                adapter=adapter,
            )
        assert exc_info.value.current_status == "CONFIRMEE"
        assert len(adapter.executed_actions) == 1


def test_pending_action_reject_performs_zero_writes() -> None:
    adapter = InMemoryStubToolsAdapter()
    recruteur = _ctx("recruteur", user_id=302)

    with Session(get_engine()) as session:
        action = create_pending_action(
            session,
            context=recruteur,
            thread_id=uuid4().hex,
            tool_name="request_manager_opinion",
            parametres={"candidature_ids": [101, 102], "question": "Votre avis technique ?"},
        )

        cancelled = reject_pending_action(session, context=recruteur, action_id=action.id)
        assert cancelled.statut == "ANNULEE"
        assert adapter.executed_actions == []

        # Impossible d'approuver après refus
        with pytest.raises(PendingActionConflictError) as exc_info:
            approve_pending_action(
                session,
                context=recruteur,
                action_id=action.id,
                adapter=adapter,
            )
        assert exc_info.value.current_status == "ANNULEE"
        assert adapter.executed_actions == []


def test_pending_action_expired_after_15_minutes_is_blocked() -> None:
    adapter = InMemoryStubToolsAdapter()
    eval_interne = _ctx("evaluateur_interne", user_id=303)
    t0 = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)

    with Session(get_engine()) as session:
        action = create_pending_action(
            session,
            context=eval_interne,
            thread_id=uuid4().hex,
            tool_name="cancel_interview",
            parametres={"entretien_id": 501, "motif": "Indisponibilité évaluateur"},
            now=t0,
        )

        with pytest.raises(PendingActionConflictError) as exc_info:
            approve_pending_action(
                session,
                context=eval_interne,
                action_id=action.id,
                adapter=adapter,
                now=t0 + PENDING_ACTION_TTL + timedelta(seconds=1),
            )
        assert exc_info.value.current_status == "EXPIREE"
        assert adapter.executed_actions == []

        refreshed = session.get(ActionEnAttente, action.id)
        assert refreshed is not None
        assert refreshed.statut == "EXPIREE"


def test_pending_action_other_user_or_revoked_role_returns_forbidden() -> None:
    adapter = InMemoryStubToolsAdapter()
    recruteur_owner = _ctx("recruteur", user_id=304)
    recruteur_other = _ctx("recruteur", user_id=305)
    same_user_demoted = _ctx("evaluateur", user_id=304)

    with Session(get_engine()) as session:
        action = create_pending_action(
            session,
            context=recruteur_owner,
            thread_id=uuid4().hex,
            tool_name="transition_candidate",
            parametres={"candidature_id": 101, "vers": "ECARTEE", "motif": "Critère manquant"},
        )

        # Autre utilisateur -> 403
        with pytest.raises(PendingActionForbiddenError):
            approve_pending_action(
                session,
                context=recruteur_other,
                action_id=action.id,
                adapter=adapter,
            )

        # Même user_id mais rôle RBAC ne permettant plus l'outil -> 403
        with pytest.raises(PendingActionForbiddenError):
            approve_pending_action(
                session,
                context=same_user_demoted,
                action_id=action.id,
                adapter=adapter,
            )

        assert adapter.executed_actions == []


# ---------------------------------------------------------------------------
# 4. Endpoint HTTP POST /api/assistant/actions/{action_id}/approve
# ---------------------------------------------------------------------------


def _mint_jwt(*, user_id: int, role: str, email: str) -> str:
    settings = get_settings()
    exp = datetime.now(UTC) + timedelta(minutes=15)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "department_id": 1,
        "email": email,
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, resolve_jwt_secret(settings), algorithm=settings.jwt_algorithm)


def test_http_approve_endpoint_enforces_idempotence_and_ownership(client: TestClient) -> None:
    owner_ctx = _ctx("recruteur", user_id=401)
    other_token = _mint_jwt(user_id=402, role="recruteur", email="other@doxa.dz")
    owner_token = _mint_jwt(user_id=401, role="recruteur", email="owner@doxa.dz")

    with Session(get_engine()) as session:
        action = create_pending_action(
            session,
            context=owner_ctx,
            thread_id=uuid4().hex,
            tool_name="transition_candidate",
            parametres={"candidature_id": 101, "vers": "ENTRETIEN", "motif": "Validé"},
        )
        action_id = action.id

    # Autre utilisateur -> HTTP 403
    resp_forbidden = client.post(
        f"/api/assistant/actions/{action_id}/approve",
        json={"decision": "approve"},
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert resp_forbidden.status_code == 403

    # Propriétaire 1ère confirmation -> HTTP 200 CONFIRMEE
    resp_ok = client.post(
        f"/api/assistant/actions/{action_id}/approve",
        json={"decision": "approve", "comment": "Confirmé par le recruteur"},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert resp_ok.status_code == 200
    assert resp_ok.json()["status"] == "CONFIRMEE"

    # Propriétaire 2ème confirmation -> HTTP 409 Conflict
    resp_conflict = client.post(
        f"/api/assistant/actions/{action_id}/approve",
        json={"decision": "approve"},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert resp_conflict.status_code == 409

    # Refus via HTTP -> HTTP 200 ANNULEE
    with Session(get_engine()) as session:
        reject_action = create_pending_action(
            session,
            context=owner_ctx,
            thread_id=uuid4().hex,
            tool_name="request_manager_opinion",
            parametres={"candidature_ids": [101], "question": "Votre avis ?"},
        )
        reject_id = reject_action.id

    resp_reject = client.post(
        f"/api/assistant/actions/{reject_id}/approve",
        json={"decision": "reject", "comment": "Non nécessaire"},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert resp_reject.status_code == 200
    assert resp_reject.json()["status"] == "ANNULEE"
