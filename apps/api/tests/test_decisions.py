"""Tests du module decisions (Étapes 8 & 9 : BE-05 / issue #6).

Les tables `syntheses`, `decisions` et `decision_opinions` sont testées sur la vraie
base PostgreSQL ; seuls les ports des modules externes pas encore fusionnés
(`auth`, `offres`, `evaluations`, `audit`, `notifications`) sont injectés.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session, select

from recrutement_api.core.db import get_engine
from recrutement_api.modules.decisions.models import Decision, DecisionOpinion, Synthese
from recrutement_api.modules.decisions.ports import (
    AuditEntryPayload,
    AuthenticatedActor,
    CandidateSnapshot,
    CriterionNoteSnapshot,
    DecisionNotificationPayload,
    DecisionPorts,
    EvaluationSnapshot,
    OfferSnapshot,
    RealizedInterviewSnapshot,
)
from recrutement_api.modules.decisions.router import get_current_actor, get_decision_ports
from recrutement_api.modules.decisions.service import compute_synthese_read

RECRUTEUR = AuthenticatedActor(user_id=10, role="recruteur", email="ines@doxa.dz")
MANAGER = AuthenticatedActor(user_id=20, role="manager", department_id=1, email="nassim@doxa.dz")
DRH = AuthenticatedActor(user_id=30, role="drh", email="samira@doxa.dz")
EVALUATEUR = AuthenticatedActor(user_id=40, role="evaluateur", email="mehdi@doxa.dz")
CANDIDAT = AuthenticatedActor(user_id=50, role="candidat", email="sarah@example.com")


@dataclass
class FakeOfferPort:
    offers: dict[int, OfferSnapshot] = field(default_factory=dict)
    candidates: dict[int, list[CandidateSnapshot]] = field(default_factory=dict)
    status_updates: list[tuple[int, str]] = field(default_factory=list)
    candidate_status_updates: list[tuple[int, list[int], list[int]]] = field(default_factory=list)
    revoked_calls: list[tuple[int, datetime]] = field(default_factory=list)
    evaluator_access_count: int = 3

    def get_offer(self, session: Session, offre_id: int) -> OfferSnapshot | None:
        return self.offers.get(offre_id)

    def update_status(self, session: Session, offre_id: int, new_status: str) -> None:
        offer = self.offers[offre_id]
        self.offers[offre_id] = OfferSnapshot(
            id=offer.id,
            titre=offer.titre,
            nb_postes=offer.nb_postes,
            statut=new_status,
            demande_id=offer.demande_id,
            manager_id=offer.manager_id,
            recruteur_id=offer.recruteur_id,
        )
        self.status_updates.append((offre_id, new_status))

    def list_candidates(self, session: Session, offre_id: int) -> Sequence[CandidateSnapshot]:
        return list(self.candidates.get(offre_id, []))

    def update_candidate_statuses(
        self,
        session: Session,
        offre_id: int,
        retained_ids: Sequence[int],
        rejected_ids: Sequence[int],
    ) -> None:
        self.candidate_status_updates.append((offre_id, list(retained_ids), list(rejected_ids)))
        retained_set = set(retained_ids)
        rejected_set = set(rejected_ids)
        updated: list[CandidateSnapshot] = []
        for cand in self.candidates.get(offre_id, []):
            if cand.id in retained_set:
                updated.append(CandidateSnapshot(cand.id, cand.email, cand.nom_complet, "RETENUE"))
            elif cand.id in rejected_set:
                updated.append(
                    CandidateSnapshot(cand.id, cand.email, cand.nom_complet, "NON_RETENUE")
                )
            else:
                updated.append(cand)
        self.candidates[offre_id] = updated

    def revoke_evaluator_accesses(
        self, session: Session, offre_id: int, revoked_at: datetime
    ) -> int:
        self.revoked_calls.append((offre_id, revoked_at))
        return self.evaluator_access_count


@dataclass
class FakeEvaluationsPort:
    evaluations: dict[int, list[EvaluationSnapshot]] = field(default_factory=dict)
    realized_interviews: dict[int, list[RealizedInterviewSnapshot]] = field(default_factory=dict)

    def list_submitted_evaluations(
        self, session: Session, offre_id: int
    ) -> Sequence[EvaluationSnapshot]:
        return list(self.evaluations.get(offre_id, []))

    def list_realized_interviews(
        self, session: Session, offre_id: int
    ) -> Sequence[RealizedInterviewSnapshot]:
        return list(self.realized_interviews.get(offre_id, []))


@dataclass
class FakeAuditPort:
    entries: list[AuditEntryPayload] = field(default_factory=list)

    def record(self, session: Session, entry: AuditEntryPayload) -> None:
        self.entries.append(entry)


@dataclass
class FakeNotificationsPort:
    sent: list[DecisionNotificationPayload] = field(default_factory=list)
    fail_on_call: int | None = None

    def notify_candidate_decision(
        self, session: Session, payload: DecisionNotificationPayload
    ) -> None:
        if self.fail_on_call is not None and len(self.sent) + 1 == self.fail_on_call:
            raise RuntimeError("SMTP down")
        self.sent.append(payload)


def _sample_offer(offre_id: int = 1, nb_postes: int = 1) -> OfferSnapshot:
    return OfferSnapshot(
        id=offre_id,
        titre="Data Analyst Senior",
        nb_postes=nb_postes,
        statut="EN_EVALUATION",
        demande_id=101,
        manager_id=MANAGER.user_id,
        recruteur_id=RECRUTEUR.user_id,
    )


def _sample_candidates() -> list[CandidateSnapshot]:
    return [
        CandidateSnapshot(1, "amina@example.com", "Amina B.", "EVALUEE"),
        CandidateSnapshot(2, "karim@example.com", "Karim Z.", "EVALUEE"),
        CandidateSnapshot(3, "nadia@example.com", "Nadia K.", "ECARTEE"),
    ]


def _sample_eval(
    *,
    evaluation_id: int,
    candidature_id: int,
    candidat_nom: str,
    evaluator_id: int,
    grille_version_id: int,
    grille_version_numero: int,
    sql_note: int,
    bi_note: int,
    recommandation: str = "favorable",
    statut: str = "SOUMISE",
) -> EvaluationSnapshot:
    return EvaluationSnapshot(
        evaluation_id=evaluation_id,
        entretien_id=evaluation_id + 100,
        candidature_id=candidature_id,
        candidat_nom=candidat_nom,
        evaluator_id=evaluator_id,
        grille_version_id=grille_version_id,
        grille_version_numero=grille_version_numero,
        statut=statut,
        recommandation=recommandation,
        appreciation_generale="Évaluation complète.",
        notes=(
            CriterionNoteSnapshot(1, "SQL", Decimal("60.00"), "INDISPENSABLE", sql_note, "OK"),
            CriterionNoteSnapshot(2, "Power BI", Decimal("40.00"), "FORMABLE", bi_note, "OK"),
        ),
    )


def _make_ports(
    *,
    nb_postes: int = 1,
    evaluations: list[EvaluationSnapshot] | None = None,
    realized: list[RealizedInterviewSnapshot] | None = None,
    candidates: list[CandidateSnapshot] | None = None,
) -> tuple[
    DecisionPorts,
    FakeOfferPort,
    FakeEvaluationsPort,
    FakeAuditPort,
    FakeNotificationsPort,
]:
    offers = FakeOfferPort(
        offers={1: _sample_offer(1, nb_postes=nb_postes)},
        candidates={1: candidates if candidates is not None else _sample_candidates()},
    )
    evals = FakeEvaluationsPort(
        evaluations={
            1: evaluations
            if evaluations is not None
            else [
                _sample_eval(
                    evaluation_id=1,
                    candidature_id=1,
                    candidat_nom="Amina B.",
                    evaluator_id=40,
                    grille_version_id=1,
                    grille_version_numero=1,
                    sql_note=5,
                    bi_note=4,
                ),
                _sample_eval(
                    evaluation_id=2,
                    candidature_id=2,
                    candidat_nom="Karim Z.",
                    evaluator_id=41,
                    grille_version_id=1,
                    grille_version_numero=1,
                    sql_note=3,
                    bi_note=4,
                    recommandation="reserve",
                ),
            ]
        },
        realized_interviews={
            1: realized
            if realized is not None
            else [
                RealizedInterviewSnapshot(101, 1, 40, True),
                RealizedInterviewSnapshot(102, 2, 41, True),
            ]
        },
    )
    audit = FakeAuditPort()
    notifs = FakeNotificationsPort()
    return (
        DecisionPorts(offers=offers, evaluations=evals, audit=audit, notifications=notifs),
        offers,
        evals,
        audit,
        notifs,
    )


@pytest.fixture
def clean_decisions_db() -> Iterator[None]:
    """Remet à zéro les tables decisions entre deux tests (TRUNCATE contourne le trigger)."""
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE decision_opinions, decisions, syntheses CASCADE"))
    yield
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE decision_opinions, decisions, syntheses CASCADE"))


def _bind(app: FastAPI, actor: AuthenticatedActor, ports: DecisionPorts) -> None:
    app.dependency_overrides[get_current_actor] = lambda: actor
    app.dependency_overrides[get_decision_ports] = lambda: ports


def test_compute_synthese_detects_version_mismatch_and_ignores_drafts() -> None:
    offer = _sample_offer(1)
    evals = [
        _sample_eval(
            evaluation_id=1,
            candidature_id=1,
            candidat_nom="Amina B.",
            evaluator_id=40,
            grille_version_id=10,
            grille_version_numero=1,
            sql_note=5,
            bi_note=3,
        ),
        _sample_eval(
            evaluation_id=2,
            candidature_id=2,
            candidat_nom="Karim Z.",
            evaluator_id=41,
            grille_version_id=11,
            grille_version_numero=2,
            sql_note=2,
            bi_note=4,
        ),
        _sample_eval(
            evaluation_id=3,
            candidature_id=2,
            candidat_nom="Karim Z.",
            evaluator_id=42,
            grille_version_id=99,
            grille_version_numero=9,
            sql_note=1,
            bi_note=1,
            statut="BROUILLON",
        ),
    ]

    result = compute_synthese_read(offer, evals, [])

    assert result.version_mismatch_detected is True
    assert result.versions_comparees == [10, 11]
    assert result.nb_evaluations_soumises == 2
    assert len(result.version_mismatch_details) == 2
    assert result.version_mismatch_details[0].grille_version_numero == 1
    assert result.version_mismatch_details[0].candidature_ids == [1]
    assert result.version_mismatch_details[1].grille_version_numero == 2
    assert result.version_mismatch_details[1].candidature_ids == [2]

    sql_crit = next(c for c in result.criteres if c.critere_id == 1)
    assert sql_crit.moyenne == 3.5
    assert sql_crit.ecart == 3
    assert sql_crit.divergence_detectee is True

    amina = next(c for c in result.candidats if c.candidature_id == 1)
    assert amina.moyenne_ponderee == 4.2


def test_unauthenticated_request_returns_401(client: TestClient) -> None:
    response = client.get("/api/offres/1/synthese")
    assert response.status_code == 401


def test_rg_31_rbac_enforcement_across_endpoints(app: FastAPI, clean_decisions_db: None) -> None:
    ports, *_ = _make_ports()
    with TestClient(app) as client:
        for actor in (EVALUATEUR, CANDIDAT):
            _bind(app, actor, ports)
            assert client.get("/api/offres/1/synthese").status_code == 403
            assert client.get("/api/offres/1/decision").status_code == 403

        for actor in (DRH, MANAGER):
            _bind(app, actor, ports)
            assert client.post("/api/offres/1/synthese/transmettre").status_code == 403

        _bind(app, RECRUTEUR, ports)
        assert (
            client.post(
                "/api/offres/1/decision/avis",
                json={"avis": "RETENIR", "candidature_ids": [1]},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/offres/1/decision/cloturer",
                json={
                    "action": "CLOTURER_RETENUE",
                    "decision_mode": "DOUBLE_VALIDATION",
                    "candidature_ids_retenues": [1],
                },
            ).status_code
            == 403
        )

        _bind(app, MANAGER, ports)
        assert (
            client.post(
                "/api/offres/1/decision/cloturer",
                json={
                    "action": "CLOTURER_RETENUE",
                    "decision_mode": "DRH_UNILATERAL_OVERRIDE",
                    "candidature_ids_retenues": [1],
                    "motif_arbitrage": "Arbitrage test",
                },
            ).status_code
            == 403
        )


def test_rg_25_transmettre_synthese_blocked_when_grid_missing(
    app: FastAPI, clean_decisions_db: None
) -> None:
    ports, *_ = _make_ports(
        realized=[
            RealizedInterviewSnapshot(101, 1, 40, True),
            RealizedInterviewSnapshot(102, 2, 41, False),
        ]
    )
    _bind(app, RECRUTEUR, ports)

    with TestClient(app) as client:
        read_resp = client.get("/api/offres/1/synthese")
        assert read_resp.status_code == 200
        assert read_resp.json()["pret_pour_transmission"] is False
        assert read_resp.json()["entretiens_sans_grille_ids"] == [102]

        tx_resp = client.post("/api/offres/1/synthese/transmettre")
        assert tx_resp.status_code == 409
        assert tx_resp.json()["detail"]["code"] == "RG_25_GRILLES_MANQUANTES"


def test_synthese_version_mismatch_persisted_on_transmission(
    app: FastAPI, clean_decisions_db: None
) -> None:
    ports, offers, _, audit, _ = _make_ports(
        evaluations=[
            _sample_eval(
                evaluation_id=1,
                candidature_id=1,
                candidat_nom="Amina B.",
                evaluator_id=40,
                grille_version_id=1,
                grille_version_numero=1,
                sql_note=5,
                bi_note=4,
            ),
            _sample_eval(
                evaluation_id=2,
                candidature_id=2,
                candidat_nom="Karim Z.",
                evaluator_id=41,
                grille_version_id=2,
                grille_version_numero=2,
                sql_note=4,
                bi_note=4,
            ),
        ]
    )
    _bind(app, RECRUTEUR, ports)

    with TestClient(app) as client:
        resp = client.post("/api/offres/1/synthese/transmettre")
        assert resp.status_code == 201
        body = resp.json()
        assert body["offre_statut"] == "EN_DECISION_FINALE"
        assert body["decision_statut"] == "EN_DECISION_FINALE"
        assert body["version_mismatch_detected"] is True
        assert body["versions_comparees"] == [1, 2]

    assert offers.status_updates == [(1, "EN_DECISION_FINALE")]
    assert audit.entries[-1].action == "synthese.transmettre"
    assert audit.entries[-1].metadata_json["version_mismatch_detected"] is True

    with Session(get_engine()) as session:
        synthese = session.exec(select(Synthese).where(Synthese.offre_id == 1)).one()
        assert synthese.version_mismatch_detected is True
        assert synthese.versions_comparees == [1, 2]


def test_cas_1_double_validation_atomic_closure(app: FastAPI, clean_decisions_db: None) -> None:
    ports, offers, _, audit, notifs = _make_ports(nb_postes=1)
    with TestClient(app) as client:
        _bind(app, RECRUTEUR, ports)
        assert client.post("/api/offres/1/synthese/transmettre").status_code == 201

        _bind(app, MANAGER, ports)
        resp = client.post(
            "/api/offres/1/decision/avis",
            json={"avis": "RETENIR", "candidature_ids": [1]},
        )
        assert resp.status_code == 201
        assert resp.json()["statut"] == "EN_DECISION_FINALE"
        assert resp.json()["aligned"] is False

        _bind(app, DRH, ports)
        # Double validation impossible avant que la DRH n'ait donné un avis aligné.
        blocked = client.post(
            "/api/offres/1/decision/cloturer",
            json={
                "action": "CLOTURER_RETENUE",
                "decision_mode": "DOUBLE_VALIDATION",
                "candidature_ids_retenues": [1],
            },
        )
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "RG_27_DOUBLE_VALIDATION_REQUIRED"

        drh_avis = client.post(
            "/api/offres/1/decision/avis",
            json={"avis": "RETENIR", "candidature_ids": [1]},
        )
        assert drh_avis.status_code == 201
        assert drh_avis.json()["aligned"] is True
        assert drh_avis.json()["closure_ready_double_validation"] is True

        close = client.post(
            "/api/offres/1/decision/cloturer",
            json={
                "action": "CLOTURER_RETENUE",
                "decision_mode": "DOUBLE_VALIDATION",
                "candidature_ids_retenues": [1],
            },
        )
        assert close.status_code == 200
        data = close.json()
        assert data["decision"]["statut"] == "CLOTUREE_RETENUE"
        assert data["decision"]["decision_mode"] == "DOUBLE_VALIDATION"
        assert data["candidatures_retenues_ids"] == [1]
        # Candidature 3 était déjà ECARTEE : ne doit pas être écrasée.
        assert data["candidatures_non_retenues_ids"] == [2]
        assert data["acces_evaluateurs_revoques"] == 3
        assert data["notifications_envoyees"] == 2

        # Une décision clôturée refuse tout nouvel avis ou nouvelle clôture.
        assert (
            client.post(
                "/api/offres/1/decision/avis",
                json={"avis": "NE_RETENIR_PERSONNE", "candidature_ids": [], "motif": "Tardif"},
            ).status_code
            == 409
        )

    assert offers.offers[1].statut == "CLOTUREE_RETENUE"
    assert len(offers.revoked_calls) == 1
    assert {n.candidature_id: n.statut_final for n in notifs.sent} == {
        1: "RETENUE",
        2: "NON_RETENUE",
    }
    assert audit.entries[-1].action == "decision.cloturer"
    assert audit.entries[-1].decision_mode == "DOUBLE_VALIDATION"


def test_disagreement_and_append_only_revision_history(
    app: FastAPI, clean_decisions_db: None
) -> None:
    ports, _, _, audit, _ = _make_ports(nb_postes=1)
    with TestClient(app) as client:
        _bind(app, RECRUTEUR, ports)
        assert client.post("/api/offres/1/synthese/transmettre").status_code == 201

        _bind(app, MANAGER, ports)
        assert (
            client.post(
                "/api/offres/1/decision/avis",
                json={"avis": "RETENIR", "candidature_ids": [1]},
            ).status_code
            == 201
        )

        # DRH diverge sans motif -> 422.
        _bind(app, DRH, ports)
        assert (
            client.post(
                "/api/offres/1/decision/avis",
                json={"avis": "RETENIR", "candidature_ids": [2]},
            ).status_code
            == 422
        )

        disagree = client.post(
            "/api/offres/1/decision/avis",
            json={
                "avis": "RETENIR",
                "candidature_ids": [2],
                "motif": "Meilleure adéquation salariale",
            },
        )
        assert disagree.status_code == 201
        assert disagree.json()["statut"] == "DESACCORD_A_ARBITRER"
        assert disagree.json()["aligned"] is False

        # Révision sans motif -> 422.
        _bind(app, MANAGER, ports)
        assert (
            client.post(
                "/api/offres/1/decision/avis",
                json={"avis": "RETENIR", "candidature_ids": [2]},
            ).status_code
            == 422
        )

        # Révision motivée -> revision_number=2, avis initial préservé, alignement retrouvé.
        revise = client.post(
            "/api/offres/1/decision/avis",
            json={
                "avis": "RETENIR",
                "candidature_ids": [2],
                "motif": "Convaincu après échange avec la DRH",
            },
        )
        assert revise.status_code == 201
        body = revise.json()
        assert body["statut"] == "EN_DECISION_FINALE"
        assert body["aligned"] is True
        manager_ops = [op for op in body["opinions"] if op["role"] == "manager"]
        assert [(op["revision_number"], op["candidature_ids"]) for op in manager_ops] == [
            (1, [1]),
            (2, [2]),
        ]

    # Vérifie que l'audit trace bien la révision.
    assert audit.entries[-1].action == "decision.avis_revise"
    assert audit.entries[-1].metadata_json["revision_number"] == 2

    # Vérifie le trigger PostgreSQL d'immutabilité (UPDATE & DELETE interdits).
    with Session(get_engine()) as session:
        first_op = session.exec(select(DecisionOpinion)).first()
        assert first_op is not None
        assert first_op.id is not None
        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(
                text("UPDATE decision_opinions SET motif = 'tampered' WHERE id = :id"),
                {"id": first_op.id},
            )
        session.rollback()
        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(
                text("DELETE FROM decision_opinions WHERE id = :id"),
                {"id": first_op.id},
            )
        session.rollback()


def test_cas_2_complement_demande_returns_offer_to_evaluation(
    app: FastAPI, clean_decisions_db: None
) -> None:
    ports, offers, _, audit, _ = _make_ports()
    with TestClient(app) as client:
        _bind(app, RECRUTEUR, ports)
        assert client.post("/api/offres/1/synthese/transmettre").status_code == 201

        _bind(app, DRH, ports)
        missing_motif = client.post(
            "/api/offres/1/decision/cloturer",
            json={"action": "DEMANDER_COMPLEMENT"},
        )
        assert missing_motif.status_code == 422

        resp = client.post(
            "/api/offres/1/decision/cloturer",
            json={
                "action": "DEMANDER_COMPLEMENT",
                "motif_arbitrage": "Vérifier les références bancaires de Amina.",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["offre_statut"] == "EN_EVALUATION"
        assert resp.json()["decision"]["opinions"][-1]["avis"] == "COMPLEMENT_DEMANDE"

    assert offers.offers[1].statut == "EN_EVALUATION"
    assert audit.entries[-1].action == "decision.complement_demande"


def test_cas_3_drh_unilateral_override_requires_motif_and_audits_mode(
    app: FastAPI, clean_decisions_db: None
) -> None:
    ports, offers, _, audit, notifs = _make_ports()
    with TestClient(app) as client:
        _bind(app, RECRUTEUR, ports)
        assert client.post("/api/offres/1/synthese/transmettre").status_code == 201

        _bind(app, DRH, ports)
        # Sans motif -> 422.
        assert (
            client.post(
                "/api/offres/1/decision/cloturer",
                json={
                    "action": "CLOTURER_SANS_SUITE",
                    "decision_mode": "DRH_UNILATERAL_OVERRIDE",
                    "motif_arbitrage": "   ",
                },
            ).status_code
            == 422
        )

        # Clôture unilatérale motivée dès l'origine (gel budgétaire).
        resp = client.post(
            "/api/offres/1/decision/cloturer",
            json={
                "action": "CLOTURER_SANS_SUITE",
                "decision_mode": "DRH_UNILATERAL_OVERRIDE",
                "motif_arbitrage": "Gel budgétaire T1 décidé par la direction.",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["decision"]["statut"] == "CLOTUREE_SANS_SUITE"
        assert body["decision"]["decision_mode"] == "DRH_UNILATERAL_OVERRIDE"
        assert body["candidatures_retenues_ids"] == []
        assert body["candidatures_non_retenues_ids"] == [1, 2]
        assert body["acces_evaluateurs_revoques"] == 3
        assert body["notifications_envoyees"] == 2

    assert offers.offers[1].statut == "CLOTUREE_SANS_SUITE"
    assert len(notifs.sent) == 2
    assert audit.entries[-1].action == "decision.override_drh"
    assert audit.entries[-1].decision_mode == "DRH_UNILATERAL_OVERRIDE"


def test_rg_26_nb_postes_and_duplicate_validation(app: FastAPI, clean_decisions_db: None) -> None:
    ports, *_ = _make_ports(nb_postes=1)
    with TestClient(app) as client:
        _bind(app, RECRUTEUR, ports)
        assert client.post("/api/offres/1/synthese/transmettre").status_code == 201

        _bind(app, MANAGER, ports)
        too_many = client.post(
            "/api/offres/1/decision/avis",
            json={"avis": "RETENIR", "candidature_ids": [1, 2]},
        )
        assert too_many.status_code == 422
        assert too_many.json()["detail"]["code"] == "RG_26_NB_POSTES_DEPASSE"

        duplicates = client.post(
            "/api/offres/1/decision/avis",
            json={"avis": "RETENIR", "candidature_ids": [1, 1]},
        )
        assert duplicates.status_code == 422
        assert duplicates.json()["detail"]["code"] == "DUPLICATE_CANDIDATURE_IDS"


def test_atomic_closure_rolls_back_on_notification_failure(
    app: FastAPI, clean_decisions_db: None
) -> None:
    ports, _, _, _, notifs = _make_ports()
    notifs.fail_on_call = 2

    with TestClient(app, raise_server_exceptions=False) as client:
        _bind(app, RECRUTEUR, ports)
        assert client.post("/api/offres/1/synthese/transmettre").status_code == 201

        _bind(app, DRH, ports)
        resp = client.post(
            "/api/offres/1/decision/cloturer",
            json={
                "action": "CLOTURER_RETENUE",
                "decision_mode": "DRH_UNILATERAL_OVERRIDE",
                "candidature_ids_retenues": [1],
                "motif_arbitrage": "Décision urgente de la direction.",
            },
        )
        assert resp.status_code == 500

    with Session(get_engine()) as session:
        decision = session.exec(select(Decision).where(Decision.offre_id == 1)).one()
        assert decision.statut == "EN_DECISION_FINALE"
        assert decision.decision_mode is None
        assert decision.cloturee_par is None
        assert decision.cloturee_le is None
