"""Tests unitaires et d'intégration du module candidatures (BE-06, RG-15, RG-17)."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session, select

from recrutement_api.core.db import get_engine, get_session
from recrutement_api.modules.candidatures import service
from recrutement_api.modules.candidatures.models import (
    CanalSource,
    Candidat,
    Candidature,
    CandidatureTransition,
    CategorieCritere,
    Motif,
    MotifApplicableA,
    StatutCandidature,
)
from recrutement_api.modules.candidatures.ports import (
    ActorContext,
    CriteriumDefinition,
    get_audit_port,
    get_current_actor,
)


@dataclass
class RecordedAuditEvent:
    action: str
    entity_type: str
    entity_id: int
    actor: ActorContext
    old_status: str | None
    new_status: str | None
    motif: str | None
    offre_id: int | None
    via_ia: bool
    metadata: dict[str, Any]


class FakeAuditAdapter:
    """Capture en mémoire les événements transmis au port d'audit."""

    def __init__(self) -> None:
        self.events: list[RecordedAuditEvent] = []

    def record_event(
        self,
        session: Session,
        *,
        action: str,
        entity_type: str,
        entity_id: int,
        actor: ActorContext,
        old_status: str | None = None,
        new_status: str | None = None,
        motif: str | None = None,
        demande_id: int | None = None,
        offre_id: int | None = None,
        fiche_version_id: int | None = None,
        via_ia: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        self.events.append(
            RecordedAuditEvent(
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                actor=actor,
                old_status=old_status,
                new_status=new_status,
                motif=motif,
                offre_id=offre_id,
                via_ia=via_ia,
                metadata=dict(metadata) if metadata else {},
            )
        )


@pytest.fixture
def db_session() -> Iterator[Session]:
    """Session PostgreSQL isolée par transaction externe + savepoints."""
    engine = get_engine()
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def audit_spy() -> FakeAuditAdapter:
    return FakeAuditAdapter()


@pytest.fixture
def recruteur_actor() -> ActorContext:
    return ActorContext(user_id=10, role="recruteur", email="ines@doxa.test")


@pytest.fixture
def manager_actor() -> ActorContext:
    return ActorContext(user_id=20, role="manager", email="nassim@doxa.test")


@pytest.fixture
def sarah_actor() -> ActorContext:
    return ActorContext(user_id=30, role="candidat", email="sarah@example.test")


@pytest.fixture
def api_client(
    app: FastAPI,
    db_session: Session,
    audit_spy: FakeAuditAdapter,
) -> Iterator[TestClient]:
    def _override_session() -> Iterator[Session]:
        yield db_session

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_audit_port] = lambda: audit_spy
    with TestClient(app) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Scoring déterministe (RG-17)
# ---------------------------------------------------------------------------


def test_rg_17_compute_deterministic_score_separates_indispensables_and_formables() -> None:
    criteria = [
        CriteriumDefinition(
            id="sql",
            libelle="SQL bancaire",
            categorie=CategorieCritere.INDISPENSABLE,
            poids=Decimal("40"),
        ),
        CriteriumDefinition(
            id="python",
            libelle="Python Data",
            categorie=CategorieCritere.INDISPENSABLE,
            poids=Decimal("30"),
        ),
        CriteriumDefinition(
            id="crm",
            libelle="Outils CRM",
            categorie=CategorieCritere.FORMABLE,
            poids=Decimal("30"),
        ),
    ]
    evaluations = {
        "sql": 100,
        "python": 80,
        "crm": 20,
    }

    result = service.compute_deterministic_score(criteria, evaluations)

    # Indispensables : (100*40 + 80*30) / 70 = 6400 / 70 = 91.43
    assert result.score_indispensables == Decimal("91.43")
    # Formables : 20*30 / 30 = 20.00
    assert result.score_formables == Decimal("20.00")
    # Total : (100*40 + 80*30 + 20*30) / 100 = 70.00
    assert result.score_total == Decimal("70.00")
    assert len(result.details) == 3


def test_rg_17_compute_deterministic_score_ignores_personal_attributes() -> None:
    criteria = [
        CriteriumDefinition(
            id=1,
            libelle="Analyse financière",
            categorie=CategorieCritere.INDISPENSABLE,
            poids=Decimal("60"),
        ),
        CriteriumDefinition(
            id=2,
            libelle="Power BI",
            categorie=CategorieCritere.FORMABLE,
            poids=Decimal("40"),
        ),
    ]
    base_eval: dict[str, Any] = {
        "1": 75,
        "2": True,  # booléen True => 100
    }
    with_bias_fields: dict[str, Any] = {
        **base_eval,
        "nom": "Benali",
        "prenom": "Sarah",
        "age": 24,
        "sexe": "F",
        "photo": "https://cdn.example/photo.png",
        "adresse": "Oran",
    }

    clean_result = service.compute_deterministic_score(criteria, base_eval)
    biased_result = service.compute_deterministic_score(criteria, with_bias_fields)

    assert biased_result == clean_result
    assert clean_result.score_indispensables == Decimal("75.00")
    assert clean_result.score_formables == Decimal("100.00")
    assert clean_result.score_total == Decimal("85.00")


def test_rg_17_compute_deterministic_score_handles_missing_and_empty_criteria() -> None:
    empty_result = service.compute_deterministic_score([], {"1": 100})
    assert empty_result.score_indispensables is None
    assert empty_result.score_formables is None
    assert empty_result.score_total == Decimal("0.00")

    criteria = [
        CriteriumDefinition(
            id="langues",
            libelle="Français / Anglais",
            categorie=CategorieCritere.INDISPENSABLE,
            poids=Decimal("100"),
        )
    ]
    missing_result = service.compute_deterministic_score(criteria, {})
    assert missing_result.score_indispensables == Decimal("0.00")
    assert missing_result.score_formables is None
    assert missing_result.score_total == Decimal("0.00")


@pytest.mark.parametrize(
    ("poids", "note"),
    [
        (Decimal("-10"), 50),
        (Decimal("50"), -1),
        (Decimal("50"), 101),
    ],
)
def test_rg_17_compute_deterministic_score_rejects_invalid_values(
    poids: Decimal,
    note: int,
) -> None:
    criteria = [
        CriteriumDefinition(
            id="crit",
            libelle="Critère",
            categorie=CategorieCritere.INDISPENSABLE,
            poids=poids,
        )
    ]
    with pytest.raises(service.InvalidScoringInputError):
        service.compute_deterministic_score(criteria, {"crit": note})


def test_apply_deterministic_score_persists_subscores(db_session: Session) -> None:
    sarah = service.get_or_create_candidat(
        db_session,
        email="sarah.scoring@example.test",
        nom="Boudiaf",
        prenom="Sarah",
    )
    assert sarah.id is not None
    cand = service.create_candidature(
        db_session,
        candidat_id=sarah.id,
        offre_id=9001,
        canal_source=CanalSource.RESEAU_PRO,
    )
    criteria = [
        CriteriumDefinition(
            id="ind",
            libelle="Indispensable",
            categorie=CategorieCritere.INDISPENSABLE,
            poids=Decimal("80"),
        ),
        CriteriumDefinition(
            id="frm",
            libelle="Formable",
            categorie=CategorieCritere.FORMABLE,
            poids=Decimal("20"),
        ),
    ]

    service.apply_deterministic_score(db_session, cand, criteria, {"ind": 90, "frm": 50})
    db_session.refresh(cand)

    assert cand.score_indispensables == Decimal("90.00")
    assert cand.score_formables == Decimal("50.00")
    assert cand.score_total == Decimal("82.00")


# ---------------------------------------------------------------------------
# Multi-candidatures indépendantes (scénario Sarah)
# ---------------------------------------------------------------------------


def test_multi_candidatures_independent_statuses_and_unique_per_offer(
    app: FastAPI,
    api_client: TestClient,
    db_session: Session,
    recruteur_actor: ActorContext,
    sarah_actor: ActorContext,
    audit_spy: FakeAuditAdapter,
) -> None:
    sarah = service.get_or_create_candidat(
        db_session,
        email="sarah.multi@example.test",
        nom="Kaci",
        prenom="Sarah",
        user_id=sarah_actor.user_id,
    )
    assert sarah.id is not None

    c_marketing = service.create_candidature(
        db_session,
        candidat_id=sarah.id,
        offre_id=101,
        canal_source=CanalSource.PLATEFORME,
    )
    c_comm = service.create_candidature(
        db_session,
        candidat_id=sarah.id,
        offre_id=102,
        canal_source=CanalSource.RESEAU_PRO,
    )
    assert c_marketing.id is not None
    assert c_comm.id is not None

    # Double candidature sur la même offre interdite (UNIQUE(candidat_id, offre_id)).
    with pytest.raises(service.DuplicateCandidatureError):
        service.create_candidature(
            db_session,
            candidat_id=sarah.id,
            offre_id=101,
            canal_source=CanalSource.INTERNE,
        )

    # Le recruteur fait avancer uniquement l'offre 101.
    service.transition_candidature(
        db_session,
        candidature_id=c_marketing.id,
        vers=StatutCandidature.EN_ANALYSE,
        actor=recruteur_actor,
        audit_port=audit_spy,
    )
    service.transition_candidature(
        db_session,
        candidature_id=c_marketing.id,
        vers=StatutCandidature.PRESELECTIONNEE,
        actor=recruteur_actor,
        audit_port=audit_spy,
    )

    # Un autre candidat ne doit pas apparaître dans l'espace de Sarah.
    other = service.get_or_create_candidat(
        db_session,
        email="autre.candidat@example.test",
        nom="Autre",
        prenom="Karim",
        user_id=999,
    )
    assert other.id is not None
    other_cand = service.create_candidature(
        db_session,
        candidat_id=other.id,
        offre_id=101,
        canal_source=CanalSource.CABINET,
    )

    app.dependency_overrides[get_current_actor] = lambda: sarah_actor
    response = api_client.get("/api/me/candidatures")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    statuts_par_offre = {item["offre_id"]: item["statut"] for item in payload["items"]}
    assert statuts_par_offre == {
        101: StatutCandidature.PRESELECTIONNEE.value,
        102: StatutCandidature.RECUE.value,
    }

    # Sarah peut consulter sa propre candidature mais pas celle d'un tiers.
    assert api_client.get(f"/api/candidatures/{c_marketing.id}").status_code == 200
    assert api_client.get(f"/api/candidatures/{other_cand.id}").status_code == 403


# ---------------------------------------------------------------------------
# Transitions et motif obligatoire à l'écartement (RG-15)
# ---------------------------------------------------------------------------


def test_rg_15_transition_ecartee_requires_valid_motif_and_audits(
    app: FastAPI,
    api_client: TestClient,
    db_session: Session,
    recruteur_actor: ActorContext,
    audit_spy: FakeAuditAdapter,
) -> None:
    candidat = service.get_or_create_candidat(
        db_session,
        email="candidat.rg15@example.test",
        nom="Mansouri",
        prenom="Amine",
    )
    assert candidat.id is not None
    cand = service.create_candidature(
        db_session,
        candidat_id=candidat.id,
        offre_id=201,
        canal_source=CanalSource.CABINET,
    )
    assert cand.id is not None

    motif_ecart = db_session.exec(
        select(Motif).where(Motif.applicable_a == MotifApplicableA.ECART.value)
    ).first()
    motif_refus = db_session.exec(
        select(Motif).where(Motif.applicable_a == MotifApplicableA.REFUS_DEMANDE.value)
    ).first()
    assert motif_ecart is not None
    assert motif_ecart.id is not None
    assert motif_refus is not None
    assert motif_refus.id is not None

    app.dependency_overrides[get_current_actor] = lambda: recruteur_actor

    # 1. Écartement sans motif => 422.
    res_missing = api_client.post(
        f"/api/candidatures/{cand.id}/transition",
        json={"vers": "ECARTEE"},
    )
    assert res_missing.status_code == 422

    # 2. Écartement avec motif d'une mauvaise catégorie => 422.
    res_wrong_motif = api_client.post(
        f"/api/candidatures/{cand.id}/transition",
        json={"vers": "ECARTEE", "motif_id": motif_refus.id},
    )
    assert res_wrong_motif.status_code == 422

    # 3. Transition invalide depuis RECUE vers RETENUE => 409.
    res_invalid = api_client.post(
        f"/api/candidatures/{cand.id}/transition",
        json={"vers": "RETENUE"},
    )
    assert res_invalid.status_code == 409

    # 4. Écartement avec motif valide => 201 + candidature_transitions + audit.
    res_ok = api_client.post(
        f"/api/candidatures/{cand.id}/transition",
        json={
            "vers": "ECARTEE",
            "motif_id": motif_ecart.id,
            "commentaire": "Formation courte uniquement, pas de projet bancaire.",
            "via_ia": True,
        },
    )
    assert res_ok.status_code == 201
    data = res_ok.json()
    assert data["de"] == "RECUE"
    assert data["vers"] == "ECARTEE"
    assert data["motif_id"] == motif_ecart.id
    assert data["via_ia"] is True

    transitions = db_session.exec(
        select(CandidatureTransition).where(CandidatureTransition.candidature_id == cand.id)
    ).all()
    assert len(transitions) == 1

    assert len(audit_spy.events) == 1
    evt = audit_spy.events[0]
    assert evt.action == "candidature.ecarter"
    assert evt.old_status == "RECUE"
    assert evt.new_status == "ECARTEE"
    assert evt.motif == motif_ecart.libelle
    assert evt.via_ia is True
    assert evt.offre_id == 201

    # 5. État terminal ECARTEE => impossible de transitionner à nouveau (409).
    res_terminal = api_client.post(
        f"/api/candidatures/{cand.id}/transition",
        json={"vers": "EN_ANALYSE"},
    )
    assert res_terminal.status_code == 409


def test_rg_15_transition_ecartee_accepts_explicit_motif(
    app: FastAPI,
    api_client: TestClient,
    db_session: Session,
    recruteur_actor: ActorContext,
    audit_spy: FakeAuditAdapter,
) -> None:
    candidat = service.get_or_create_candidat(
        db_session,
        email="candidat.explicite@example.test",
        nom="Cherif",
        prenom="Yacine",
    )
    assert candidat.id is not None
    cand = service.create_candidature(
        db_session,
        candidat_id=candidat.id,
        offre_id=202,
        canal_source=CanalSource.INTERNE,
    )
    assert cand.id is not None

    app.dependency_overrides[get_current_actor] = lambda: recruteur_actor
    res = api_client.post(
        f"/api/candidatures/{cand.id}/transition",
        json={"vers": "ECARTEE", "motif_explicite": "Niveau SQL insuffisant"},
    )
    assert res.status_code == 201
    assert res.json()["commentaire"] == "Niveau SQL insuffisant"
    assert audit_spy.events[-1].motif == "Niveau SQL insuffisant"


# ---------------------------------------------------------------------------
# Filtres, recherche, tri, pagination (scénario 300 CV) et absence de N+1
# ---------------------------------------------------------------------------


def test_list_offre_candidatures_300_cvs_pagination_filters_sort_without_n_plus_1(
    app: FastAPI,
    api_client: TestClient,
    db_session: Session,
    recruteur_actor: ActorContext,
) -> None:
    offre_id = 300
    base_time = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    canaux = list(CanalSource)

    candidats = [
        Candidat(
            email=f"cv-{idx:03d}@example.test",
            nom=f"Nom{idx:03d}" if idx != 5 else "Special%Name_5",
            prenom=f"Prenom{idx:03d}",
        )
        for idx in range(300)
    ]
    db_session.add_all(candidats)
    db_session.flush()

    candidatures = [
        Candidature(
            candidat_id=c.id or 0,
            offre_id=offre_id,
            canal_source=canaux[idx % len(canaux)].value,
            statut=(
                StatutCandidature.PRESELECTIONNEE.value
                if idx % 3 == 0
                else StatutCandidature.RECUE.value
            ),
            score_indispensables=(None if idx % 10 == 0 else Decimal(str((idx * 7) % 101))),
            score_formables=(None if idx % 10 == 0 else Decimal(str((idx * 5) % 101))),
            score_total=(None if idx % 10 == 0 else Decimal(str((idx * 3) % 101))),
            recue_le=base_time + timedelta(minutes=idx),
        )
        for idx, c in enumerate(candidats)
    ]
    db_session.add_all(candidatures)
    db_session.commit()

    app.dependency_overrides[get_current_actor] = lambda: recruteur_actor

    # page_size > 100 rejeté par validation FastAPI.
    assert (
        api_client.get(f"/api/offres/{offre_id}/candidatures?page=1&page_size=101").status_code
        == 422
    )

    # Comptage SQL strict pour prouver l'absence de requêtes N+1 (hors SAVEPOINT de la fixture).
    executed_queries: list[str] = []

    def _count_queries(*args: Any) -> None:
        statement = str(args[2]).lstrip()
        if statement.upper().startswith("SELECT"):
            executed_queries.append(statement)

    event.listen(db_session.get_bind(), "before_cursor_execute", _count_queries)
    try:
        res_page = api_client.get(
            f"/api/offres/{offre_id}/candidatures",
            params={
                "page": 1,
                "page_size": 100,
                "sort_by": "score_total",
                "sort_dir": "desc",
            },
        )
    finally:
        event.remove(db_session.get_bind(), "before_cursor_execute", _count_queries)

    assert res_page.status_code == 200
    body = res_page.json()
    assert body["total"] == 300
    assert body["total_pages"] == 3
    assert len(body["items"]) == 100
    assert body["counts_by_statut"] == {
        StatutCandidature.PRESELECTIONNEE.value: 100,
        StatutCandidature.RECUE.value: 200,
    }
    # Strictement 3 requêtes : COUNT(*), SELECT JOIN paginé, GROUP BY statut.
    assert len(executed_queries) == 3

    scores = [Decimal(item["score_total"]) for item in body["items"]]
    assert scores == sorted(scores, reverse=True)

    # Dernière page : les scores NULL sont bien placés en fin de liste (NULLS LAST).
    last_page = api_client.get(
        f"/api/offres/{offre_id}/candidatures",
        params={"page": 3, "page_size": 100, "sort_by": "score_total", "sort_dir": "desc"},
    ).json()
    assert last_page["items"][-1]["score_total"] is None

    # Filtre canal_source + statut combinés.
    filtered = api_client.get(
        f"/api/offres/{offre_id}/candidatures",
        params={"canal_source": "CABINET", "statut": "PRESELECTIONNEE", "page_size": 100},
    ).json()
    assert filtered["total"] == 25
    assert all(
        item["canal_source"] == "CABINET" and item["statut"] == "PRESELECTIONNEE"
        for item in filtered["items"]
    )

    # Recherche q avec échappement des jokers SQL (% et _).
    escaped = api_client.get(
        f"/api/offres/{offre_id}/candidatures",
        params={"q": "Special%Name_5"},
    ).json()
    assert escaped["total"] == 1
    assert escaped["items"][0]["candidat"]["nom"] == "Special%Name_5"


# ---------------------------------------------------------------------------
# Avis Manager non bloquant & Motifs de référence
# ---------------------------------------------------------------------------


def test_avis_manager_request_and_response_flow(
    app: FastAPI,
    api_client: TestClient,
    db_session: Session,
    recruteur_actor: ActorContext,
    manager_actor: ActorContext,
    audit_spy: FakeAuditAdapter,
) -> None:
    candidat = service.get_or_create_candidat(
        db_session,
        email="candidat.avis@example.test",
        nom="Touati",
        prenom="Nadia",
    )
    assert candidat.id is not None
    cand = service.create_candidature(
        db_session,
        candidat_id=candidat.id,
        offre_id=401,
        canal_source=CanalSource.PLATEFORME,
    )
    assert cand.id is not None

    app.dependency_overrides[get_current_actor] = lambda: recruteur_actor
    req_res = api_client.post(
        f"/api/candidatures/{cand.id}/avis-manager",
        json={"question": "Ce profil CRM formable convient-il pour Oran ?"},
    )
    assert req_res.status_code == 201
    avis_id = req_res.json()["id"]
    assert req_res.json()["avis"] is None

    # Le recruteur ne peut pas répondre à la place du manager.
    assert (
        api_client.patch(
            f"/api/candidatures/{cand.id}/avis-manager/{avis_id}",
            json={"avis": "favorable"},
        ).status_code
        == 403
    )

    app.dependency_overrides[get_current_actor] = lambda: manager_actor
    # Mauvais candidature_id => 404 (protection IDOR).
    assert (
        api_client.patch(
            f"/api/candidatures/{cand.id + 999}/avis-manager/{avis_id}",
            json={"avis": "favorable"},
        ).status_code
        == 404
    )

    resp_res = api_client.patch(
        f"/api/candidatures/{cand.id}/avis-manager/{avis_id}",
        json={"avis": "favorable", "commentaire": "Solide expérience commerciale."},
    )
    assert resp_res.status_code == 200
    assert resp_res.json()["avis"] == "favorable"
    assert resp_res.json()["repondu_le"] is not None

    # Visible dans le détail candidature, sans avoir bloqué/changé le statut.
    detail = api_client.get(f"/api/candidatures/{cand.id}").json()
    assert detail["statut"] == "RECUE"
    assert len(detail["avis_manager"]) == 1
    assert detail["avis_manager"][0]["avis"] == "favorable"
    assert len(audit_spy.events) == 2


def test_get_motifs_filters_by_applicable_a(
    app: FastAPI,
    api_client: TestClient,
    recruteur_actor: ActorContext,
) -> None:
    app.dependency_overrides[get_current_actor] = lambda: recruteur_actor
    res = api_client.get("/api/motifs", params={"applicable_a": "ecart"})
    assert res.status_code == 200
    items = res.json()
    assert len(items) >= 1
    assert all(item["applicable_a"] == "ecart" for item in items)


# ---------------------------------------------------------------------------
# Contrôle d'accès (fail-closed 401 + RBAC 403)
# ---------------------------------------------------------------------------


def test_endpoints_fail_closed_with_401_without_auth_override(
    app: FastAPI,
    api_client: TestClient,
) -> None:
    app.dependency_overrides.pop(get_current_actor, None)
    assert api_client.get("/api/offres/1/candidatures").status_code == 401
    assert api_client.get("/api/me/candidatures").status_code == 401
    assert api_client.get("/api/motifs").status_code == 401


def test_rbac_denies_unauthorized_roles(
    app: FastAPI,
    api_client: TestClient,
    sarah_actor: ActorContext,
    manager_actor: ActorContext,
    recruteur_actor: ActorContext,
) -> None:
    evaluateur = ActorContext(user_id=40, role="evaluateur", email="mehdi@doxa.test")

    app.dependency_overrides[get_current_actor] = lambda: evaluateur
    assert api_client.get("/api/offres/1/candidatures").status_code == 403
    assert api_client.get("/api/candidatures/1").status_code == 403

    app.dependency_overrides[get_current_actor] = lambda: sarah_actor
    assert api_client.get("/api/offres/1/candidatures").status_code == 403
    assert api_client.get("/api/motifs").status_code == 403
    assert (
        api_client.post("/api/candidatures/1/transition", json={"vers": "EN_ANALYSE"}).status_code
        == 403
    )

    app.dependency_overrides[get_current_actor] = lambda: manager_actor
    assert (
        api_client.post("/api/candidatures/1/transition", json={"vers": "EN_ANALYSE"}).status_code
        == 403
    )

    app.dependency_overrides[get_current_actor] = lambda: recruteur_actor
    assert api_client.get("/api/me/candidatures").status_code == 403
