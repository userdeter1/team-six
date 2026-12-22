"""Tests E2E du dispatcher live A0 -> LangGraph (A1..A9) via `/api/assistant/chat`."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from fastapi.testclient import TestClient

from recrutement_api.core.config import get_settings
from recrutement_api.modules.assistant.context import resolve_jwt_secret


def _auth_headers(*, user_id: int, role: str, email: str, department_id: int = 1) -> dict[str, str]:
    settings = get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "department_id": department_id,
        "email": email,
        "exp": int((now + timedelta(minutes=15)).timestamp()),
    }
    token = jwt.encode(payload, resolve_jwt_secret(settings), algorithm=settings.jwt_algorithm)
    return {"Authorization": f"Bearer {token}"}


def test_live_dispatch_manager_a1_grill_me_prefills_demande_form(client: TestClient) -> None:
    response = client.post(
        "/api/assistant/chat",
        json={
            "message": "J'ai besoin d'un développeur polyvalent à Alger pour une création de poste"
        },
        headers=_auth_headers(user_id=3101, role="manager", email="nassim.live@doxa.dz"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["assistant"] == "A1"
    assert body["open_panel"] is not None
    assert body["open_panel"]["panel_id"] == "demande_form"
    params = body["open_panel"]["params"]
    assert params["auto_submit"] is False
    assert params["intitule"]
    assert isinstance(params["criteres_indispensables"], list)
    assert any(b["type"] == "run_log_drawer" for b in body["ui_blocks"])
    # Un seul run_log_drawer (pas de doublon entre le sous-graphe et service.py)
    assert sum(1 for b in body["ui_blocks"] if b["type"] == "run_log_drawer") == 1


def test_live_dispatch_recruteur_a4_rag_executes_real_workflow(client: TestClient) -> None:
    response = client.post(
        "/api/assistant/chat",
        json={"message": "Quels candidats maîtrisent Power BI en contexte bancaire ?"},
        headers=_auth_headers(user_id=3102, role="recruteur", email="ines.live@doxa.dz"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["assistant"] == "A4"
    assert body["run_id"]
    assert sum(1 for b in body["ui_blocks"] if b["type"] == "run_log_drawer") == 1


def test_live_dispatch_evaluateur_a6_unavailability_interrupt_and_approve(
    client: TestClient,
) -> None:
    headers = _auth_headers(user_id=3103, role="evaluateur", email="mehdi.live@doxa.dz")
    chat_res = client.post(
        "/api/assistant/chat",
        json={
            "message": (
                "Je me désiste mardi après-midi (2026-12-23T14:00:00Z/2026-12-23T17:00:00Z) "
                "pour cause de déplacement client urgent"
            )
        },
        headers=headers,
    )
    assert chat_res.status_code == 200
    body = chat_res.json()
    assert body["assistant"] == "A6"
    assert body["status"] == "AWAITING_APPROVAL"

    approval_blocks = [b for b in body["ui_blocks"] if b["type"] == "approval_card"]
    assert len(approval_blocks) == 1
    action_id = approval_blocks[0]["props"]["action_id"]
    assert action_id

    approve_res = client.post(
        f"/api/assistant/actions/{action_id}/approve",
        json={"decision": "approve", "comment": "Confirmé par Mehdi"},
        headers=headers,
    )
    assert approve_res.status_code == 200
    assert approve_res.json()["status"] == "CONFIRMEE"


def test_live_dispatch_drh_a8_synthesis_returns_explicit_state(client: TestClient) -> None:
    response = client.post(
        "/api/assistant/chat",
        json={"message": "Résumer les divergences entre évaluateurs sur l'offre active"},
        headers=_auth_headers(user_id=3104, role="drh", email="samira.live@doxa.dz"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["assistant"] == "A8"
    assert body["status"] in ("OK", "MISSING_PARAMETER")
    assert sum(1 for b in body["ui_blocks"] if b["type"] == "run_log_drawer") == 1
