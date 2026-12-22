"""Tests du module audit (BE-02 / issue #3 : journal immuable & timeline RBAC)."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session

from recrutement_api.core.db import get_engine
from recrutement_api.modules.audit import (
    AuditActor,
    AuditDecisionMode,
    AuditTimelineFilters,
    record_audit_event,
)
from recrutement_api.modules.audit.errors import AuditValidationError
from recrutement_api.modules.audit.router import get_audit_scope_port, get_current_actor
from recrutement_api.modules.audit.service import list_audit_timeline

DRH = AuditActor(user_id=1, role="drh", email="samira@doxa.dz")
MANAGER = AuditActor(user_id=2, role="manager", email="nassim@doxa.dz")
RECRUTEUR = AuditActor(user_id=3, role="recruteur", email="ines@doxa.dz")
EVALUATEUR = AuditActor(user_id=4, role="evaluateur", email="mehdi@doxa.dz")
EVALUATEUR_INTERNE = AuditActor(user_id=5, role="evaluateur_interne", email="eval@doxa.dz")
CANDIDAT = AuditActor(user_id=6, role="candidat", email="sarah@example.com")


@dataclass
class FakeScopePort:
    manager_demandes: dict[int, list[int]] = field(default_factory=dict)
    recruteur_offres: dict[int, list[int]] = field(default_factory=dict)

    def list_manager_demande_ids(self, session: Session, manager_id: int) -> Sequence[int]:
        return list(self.manager_demandes.get(manager_id, []))

    def list_recruteur_offre_ids(self, session: Session, recruteur_id: int) -> Sequence[int]:
        return list(self.recruteur_offres.get(recruteur_id, []))


@pytest.fixture
def clean_audit_db() -> Iterator[None]:
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE audit_logs RESTART IDENTITY"))
    yield
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE audit_logs RESTART IDENTITY"))


def _bind(app: FastAPI, actor: AuditActor, scope_port: FakeScopePort | None = None) -> None:
    app.dependency_overrides[get_current_actor] = lambda: actor
    if scope_port is not None:
        app.dependency_overrides[get_audit_scope_port] = lambda: scope_port


def _seed_events() -> None:
    with Session(get_engine()) as session:
        record_audit_event(
            session,
            action="demande.valider",
            entity_type="demande",
            entity_id=10,
            actor=DRH,
            old_status="EN_EXAMEN_DRH",
            new_status="VALIDEE",
            motif="Besoin confirmé pour T1.",
            demande_id=10,
            fiche_version_id=1,
            metadata={"departement": "Commercial"},
        )
        record_audit_event(
            session,
            action="candidature.ecarter",
            entity_type="candidature",
            entity_id=501,
            actor=RECRUTEUR,
            old_status="EN_ANALYSE",
            new_status="ECARTEE",
            motif="Formation 2 jours insuffisante.",
            demande_id=10,
            offre_id=100,
            via_ia=True,
            metadata={"motif_code": "EXP_INSUFF"},
        )
        record_audit_event(
            session,
            action="decision.override_drh",
            entity_type="decision",
            entity_id=900,
            actor=DRH,
            old_status="DESACCORD_A_ARBITRER",
            new_status="CLOTUREE_SANS_SUITE",
            decision_mode=AuditDecisionMode.DRH_UNILATERAL_OVERRIDE.value,
            motif="Gel budgétaire direction.",
            demande_id=20,
            offre_id=200,
            via_ia=False,
        )
        record_audit_event(
            session,
            action="document.access_denied",
            entity_type="document",
            entity_id=77,
            actor=EVALUATEUR,
            motif="Accès révoqué après clôture.",
            demande_id=20,
            offre_id=200,
            metadata={"http_status": 403},
        )
        session.commit()


# ---------------------------------------------------------------------------
# Tests unitaires (sans base de données)
# ---------------------------------------------------------------------------


def test_audit_routes_are_strictly_read_only(client: TestClient) -> None:
    assert client.get("/api/audit/timeline").status_code == 401
    assert client.post("/api/audit/timeline", json={}).status_code == 405
    assert client.put("/api/audit/timeline", json={}).status_code == 405
    assert client.patch("/api/audit/timeline", json={}).status_code == 405
    assert client.delete("/api/audit/timeline").status_code == 405


def test_record_audit_event_rejects_invalid_inputs() -> None:
    with Session(get_engine()) as session:
        with pytest.raises(AuditValidationError, match="action"):
            record_audit_event(
                session,
                action="   ",
                entity_type="demande",
                entity_id=1,
                actor=DRH,
            )
        with pytest.raises(AuditValidationError, match="Mode de décision invalide"):
            record_audit_event(
                session,
                action="decision.cloturer",
                entity_type="decision",
                entity_id=1,
                actor=DRH,
                decision_mode="UNSUPPORTED_MODE",
            )


def test_timeline_pagination_rejects_limit_above_100(client: TestClient) -> None:
    response = client.get("/api/audit/timeline?limit=101")
    # Authentification exécutée avant ou validation query -> 401 ou 422 selon ordre FastAPI.
    assert response.status_code in {401, 422}


# ---------------------------------------------------------------------------
# Tests d'intégration PostgreSQL
# ---------------------------------------------------------------------------


def test_audit_logs_table_is_append_only_via_trigger(clean_audit_db: None) -> None:
    _seed_events()

    with Session(get_engine()) as session:
        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(text("UPDATE audit_logs SET motif = 'tampered' WHERE id = 1"))
        session.rollback()

        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(text("DELETE FROM audit_logs WHERE id = 1"))
        session.rollback()


def test_record_audit_event_persists_full_payload_atomically(clean_audit_db: None) -> None:
    with Session(get_engine()) as session:
        created = record_audit_event(
            session,
            action="demande.valider",
            entity_type="demande",
            entity_id=42,
            actor=DRH,
            old_status="EN_EXAMEN_DRH",
            new_status="VALIDEE",
            motif="  Validation complète  ",
            demande_id=42,
            offre_id=None,
            fiche_version_id=1,
            via_ia=False,
            metadata={"source": "ui"},
        )
        session.rollback()

    with Session(get_engine()) as session:
        result = list_audit_timeline(
            session,
            actor=DRH,
            scope_port=FakeScopePort(),
            filters=AuditTimelineFilters(),
        )
        assert result.total == 0
        assert created.motif == "Validation complète"

    # Commit effectif -> visible dans la timeline.
    with Session(get_engine()) as session:
        persisted = record_audit_event(
            session,
            action="demande.valider",
            entity_type="demande",
            entity_id=42,
            actor=DRH,
            old_status="EN_EXAMEN_DRH",
            new_status="VALIDEE",
            motif="Validation confirmée",
            demande_id=42,
            fiche_version_id=1,
            metadata={"source": "ui"},
        )
        session.commit()

    with Session(get_engine()) as session:
        result = list_audit_timeline(
            session,
            actor=DRH,
            scope_port=FakeScopePort(),
            filters=AuditTimelineFilters(demande_id=42),
        )
        assert result.total == 1
        assert result.items[0].id == persisted.id
        assert result.items[0].metadata_json == {"source": "ui"}


def test_drh_timeline_filters_order_and_pagination(app: FastAPI, clean_audit_db: None) -> None:
    _seed_events()
    _bind(app, DRH, FakeScopePort())

    with TestClient(app) as client:
        all_asc = client.get("/api/audit/timeline")
        assert all_asc.status_code == 200
        body = all_asc.json()
        assert body["total"] == 4
        assert body["order"] == "asc"
        assert [item["action"] for item in body["items"]] == [
            "demande.valider",
            "candidature.ecarter",
            "decision.override_drh",
            "document.access_denied",
        ]

        all_desc = client.get("/api/audit/timeline?order=desc&limit=2&offset=0")
        assert all_desc.status_code == 200
        desc_body = all_desc.json()
        assert desc_body["total"] == 4
        assert len(desc_body["items"]) == 2
        assert desc_body["items"][0]["action"] == "document.access_denied"

        by_demande = client.get("/api/audit/timeline?demande_id=10")
        assert by_demande.status_code == 200
        assert by_demande.json()["total"] == 2

        by_offre = client.get("/api/audit/timeline?offre_id=200")
        assert by_offre.status_code == 200
        assert by_offre.json()["total"] == 2

        by_entity = client.get("/api/audit/timeline?entity_type=decision")
        assert by_entity.status_code == 200
        assert by_entity.json()["total"] == 1
        assert by_entity.json()["items"][0]["decision_mode"] == "DRH_UNILATERAL_OVERRIDE"

        by_role = client.get("/api/audit/timeline?actor_role=evaluateur")
        assert by_role.status_code == 200
        assert by_role.json()["total"] == 1
        assert by_role.json()["items"][0]["action"] == "document.access_denied"

        by_ia = client.get("/api/audit/timeline?via_ia=true")
        assert by_ia.status_code == 200
        assert by_ia.json()["total"] == 1
        assert by_ia.json()["items"][0]["action"] == "candidature.ecarter"

        assert client.get("/api/audit/timeline?limit=101").status_code == 422


def test_rg_31_timeline_rbac_and_scope_isolation(app: FastAPI, clean_audit_db: None) -> None:
    _seed_events()
    scope_port = FakeScopePort(
        manager_demandes={MANAGER.user_id: [10]},
        recruteur_offres={RECRUTEUR.user_id: [100]},
    )

    with TestClient(app) as client:
        # Manager : uniquement ses demandes (10).
        _bind(app, MANAGER, scope_port)
        mgr_ok = client.get("/api/audit/timeline")
        assert mgr_ok.status_code == 200
        assert mgr_ok.json()["total"] == 2
        assert {item["demande_id"] for item in mgr_ok.json()["items"]} == {10}
        assert client.get("/api/audit/timeline?demande_id=20").status_code == 403

        # Recruteur : uniquement ses offres (100).
        _bind(app, RECRUTEUR, scope_port)
        rec_ok = client.get("/api/audit/timeline")
        assert rec_ok.status_code == 200
        assert rec_ok.json()["total"] == 1
        assert rec_ok.json()["items"][0]["offre_id"] == 100
        assert client.get("/api/audit/timeline?offre_id=200").status_code == 403

        # Évaluateurs et candidats : 403 Forbidden.
        for forbidden_actor in (EVALUATEUR, EVALUATEUR_INTERNE, CANDIDAT):
            _bind(app, forbidden_actor, scope_port)
            assert client.get("/api/audit/timeline").status_code == 403
