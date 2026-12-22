"""Tests du module demandes (BE-03 / issue #4 : pondération, versioning v1/v2 & examen DRH)."""

import secrets
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session, col, select

from recrutement_api.core.db import get_engine
from recrutement_api.core.security import hash_password
from recrutement_api.modules.audit.models import AuditLog
from recrutement_api.modules.auth import AuthenticatedUser, UserRole, get_current_user
from recrutement_api.modules.auth.models import User
from recrutement_api.modules.demandes import (
    CritereCategorie,
    DemandeStatus,
    ModeVerification,
    compute_rank_weights,
)
from recrutement_api.modules.demandes.errors import DemandeValidationError
from recrutement_api.modules.demandes.schemas import CritereInput
from recrutement_api.modules.organisation.models import Department

# ---------------------------------------------------------------------------
# Tests unitaires (sans base de données)
# ---------------------------------------------------------------------------


def _crit(
    rang: int,
    *,
    categorie: CritereCategorie = CritereCategorie.INDISPENSABLE,
    poids: Decimal | None = None,
) -> CritereInput:
    return CritereInput(
        libelle=f"Critère {rang}",
        categorie=categorie,
        rang=rang,
        poids=poids,
        mode_verification=ModeVerification.ENTRETIEN,
    )


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 7])
def test_rg_04_auto_rank_weights_always_sum_to_100(n: int) -> None:
    criteres = [_crit(r) for r in range(1, n + 1)]
    weighted = compute_rank_weights(criteres)

    weights = [w for _, w in weighted]
    assert sum(weights, Decimal("0.00")) == Decimal("100.00")
    assert weights == sorted(weights, reverse=True)


def test_rg_04_auto_rank_weights_exact_values_for_three_criteria() -> None:
    # (3+1-r) = [3, 2, 1], total = 6 -> 50.00, 33.33, 16.67
    criteres = [
        _crit(3, categorie=CritereCategorie.FORMABLE),
        _crit(1, categorie=CritereCategorie.INDISPENSABLE),
        _crit(2, categorie=CritereCategorie.FORMABLE),
    ]
    weighted = compute_rank_weights(criteres)
    assert [(c.rang, w) for c, w in weighted] == [
        (1, Decimal("50.00")),
        (2, Decimal("33.33")),
        (3, Decimal("16.67")),
    ]


def test_rg_04_manual_weights_and_rank_validation() -> None:
    ok = compute_rank_weights(
        [
            _crit(1, poids=Decimal("60.00")),
            _crit(2, categorie=CritereCategorie.FORMABLE, poids=Decimal("40.00")),
        ]
    )
    assert sum((w for _, w in ok), Decimal("0.00")) == Decimal("100.00")

    with pytest.raises(DemandeValidationError, match=r"100\.00"):
        compute_rank_weights([_crit(1, poids=Decimal("55.00")), _crit(2, poids=Decimal("40.00"))])

    with pytest.raises(DemandeValidationError, match="soit tous les poids"):
        compute_rank_weights([_crit(1, poids=Decimal("60.00")), _crit(2, poids=None)])

    with pytest.raises(DemandeValidationError, match="uniques et continus"):
        compute_rank_weights([_crit(1), _crit(3)])


def test_unauthenticated_demandes_endpoints_return_401(client: TestClient) -> None:
    assert client.get("/api/demandes").status_code == 401
    assert client.post("/api/demandes", json={}).status_code == 401


# ---------------------------------------------------------------------------
# Fixtures PostgreSQL
# ---------------------------------------------------------------------------


@pytest.fixture
def demandes_db() -> Iterator[dict[str, Any]]:
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE demande_precisions, demande_criteria, fiche_versions, "
                "demandes, audit_logs, users, departments RESTART IDENTITY CASCADE"
            )
        )

    pw_hash = hash_password(f"Doxa-{secrets.token_urlsafe(12)}!")
    with Session(engine) as session:
        dept = Department(
            nom="Commercial",
            criteres_defaut=[],
            langues_defaut=["fr", "en"],
        )
        session.add(dept)
        session.flush()
        assert dept.id is not None

        nassim = User(
            email="nassim@doxa.dz",
            nom="Manager",
            prenom="Nassim",
            role=UserRole.MANAGER.value,
            department_id=dept.id,
            password_hash=pw_hash,
            actif=True,
        )
        other_mgr = User(
            email="autre.mgr@doxa.dz",
            nom="Manager",
            prenom="Leila",
            role=UserRole.MANAGER.value,
            department_id=dept.id,
            password_hash=pw_hash,
            actif=True,
        )
        samira = User(
            email="samira@doxa.dz",
            nom="DRH",
            prenom="Samira",
            role=UserRole.DRH.value,
            department_id=None,
            password_hash=pw_hash,
            actif=True,
        )
        mehdi = User(
            email="mehdi@doxa.dz",
            nom="Évaluateur",
            prenom="Mehdi",
            role=UserRole.EVALUATEUR.value,
            department_id=dept.id,
            password_hash=pw_hash,
            actif=True,
        )
        session.add_all([nassim, other_mgr, samira, mehdi])
        session.commit()

        assert nassim.id is not None
        assert other_mgr.id is not None
        assert samira.id is not None
        assert mehdi.id is not None

        yield {
            "department_id": dept.id,
            "nassim": AuthenticatedUser(
                id=nassim.id,
                email=nassim.email,
                nom=nassim.nom,
                prenom=nassim.prenom,
                role=UserRole.MANAGER,
                department_id=dept.id,
                actif=True,
            ),
            "other_manager": AuthenticatedUser(
                id=other_mgr.id,
                email=other_mgr.email,
                nom=other_mgr.nom,
                prenom=other_mgr.prenom,
                role=UserRole.MANAGER,
                department_id=dept.id,
                actif=True,
            ),
            "samira": AuthenticatedUser(
                id=samira.id,
                email=samira.email,
                nom=samira.nom,
                prenom=samira.prenom,
                role=UserRole.DRH,
                department_id=None,
                actif=True,
            ),
            "mehdi": AuthenticatedUser(
                id=mehdi.id,
                email=mehdi.email,
                nom=mehdi.nom,
                prenom=mehdi.prenom,
                role=UserRole.EVALUATEUR,
                department_id=dept.id,
                actif=True,
            ),
        }

    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE demande_precisions, demande_criteria, fiche_versions, "
                "demandes, audit_logs, users, departments RESTART IDENTITY CASCADE"
            )
        )


def _as_user(app: FastAPI, user: AuthenticatedUser) -> None:
    app.dependency_overrides[get_current_user] = lambda: user


def _sample_payload(department_id: int, **overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "department_id": department_id,
        "cause": "hausse_activite",
        "justification": "Renforcer l'équipe commerciale sur l'Ouest algérien.",
        "intitule": "Chargé de clientèle",
        "missions": "Prospection et suivi portefeuille clients B2B.",
        "responsabilites": "Développer le CA sur Oran et Tlemcen.",
        "nb_postes": 3,
        "lieux": [
            {"wilaya": "Oran", "nb_postes": 2},
            {"wilaya": "Tlemcen", "nb_postes": 1},
        ],
        "experience_min_mois": 12,
        "langues": [{"langue": "fr", "niveau": "courant", "categorie": "INDISPENSABLE"}],
        "type_contrat": "CDI",
        "criteres": [
            {
                "libelle": "Maîtrise FR/EN",
                "categorie": "INDISPENSABLE",
                "rang": 1,
                "mode_verification": "entretien",
            },
            {
                "libelle": "Expérience commerciale",
                "categorie": "FORMABLE",
                "rang": 2,
                "mode_verification": "cv",
            },
            {
                "libelle": "Outils CRM",
                "categorie": "FORMABLE",
                "rang": 3,
                "mode_verification": "test",
            },
        ],
    }
    data.update(overrides)
    return data


# ---------------------------------------------------------------------------
# Tests d'intégration PostgreSQL
# ---------------------------------------------------------------------------


def test_rg_01_02_03_business_validations_on_create(
    app: FastAPI, demandes_db: dict[str, Any]
) -> None:
    _as_user(app, demandes_db["nassim"])
    dept_id = demandes_db["department_id"]

    with TestClient(app) as client:
        # RG-01 : aucun critère INDISPENSABLE
        no_indisp = _sample_payload(
            dept_id,
            criteres=[{"libelle": "CRM", "categorie": "FORMABLE", "rang": 1}],
        )
        r1 = client.post("/api/demandes", json=no_indisp)
        assert r1.status_code == 422
        assert r1.json()["detail"]["code"] == "RG_01_INDISPENSABLE_REQUIRED"

        # RG-02 : cause=depart sans poste_remplace
        depart = _sample_payload(dept_id, cause="depart", poste_remplace="  ")
        r2 = client.post("/api/demandes", json=depart)
        assert r2.status_code == 422
        assert r2.json()["detail"]["code"] == "RG_02_POSTE_REMPLACE_REQUIRED"

        # RG-03 : somme lieux != nb_postes
        bad_lieux = _sample_payload(
            dept_id,
            nb_postes=3,
            lieux=[{"wilaya": "Oran", "nb_postes": 1}, {"wilaya": "Tlemcen", "nb_postes": 1}],
        )
        r3 = client.post("/api/demandes", json=bad_lieux)
        assert r3.status_code == 422
        assert r3.json()["detail"]["code"] == "RG_03_LIEUX_SUM_MISMATCH"


def test_precision_workflow_creates_v2_and_validation_locks_immutably(
    app: FastAPI, demandes_db: dict[str, Any]
) -> None:
    dept_id = demandes_db["department_id"]
    with TestClient(app) as client:
        _as_user(app, demandes_db["nassim"])
        created = client.post("/api/demandes", json=_sample_payload(dept_id))
        assert created.status_code == 201
        demande_id = created.json()["id"]
        assert created.json()["statut"] == DemandeStatus.BROUILLON.value
        assert [c["poids"] for c in created.json()["versions"][0]["criteres"]] == [
            "50.00",
            "33.33",
            "16.67",
        ]

        # Soumission par Nassim
        submitted = client.post(f"/api/demandes/{demande_id}/soumettre")
        assert submitted.status_code == 200
        assert submitted.json()["statut"] == DemandeStatus.EN_EXAMEN_DRH.value

        # Manager ne peut pas examiner/valider sa propre demande -> 403 (RG-07)
        forbidden = client.post(
            f"/api/demandes/{demande_id}/examiner",
            json={"decision": "VALIDER"},
        )
        assert forbidden.status_code == 403

        # DRH demande des précisions : au moins 1 question obligatoire (RG-08)
        _as_user(app, demandes_db["samira"])
        no_q = client.post(
            f"/api/demandes/{demande_id}/examiner",
            json={"decision": "PRECISION_DEMANDEE", "questions": []},
        )
        assert no_q.status_code == 422
        assert no_q.json()["detail"]["code"] == "RG_08_QUESTIONS_REQUIRED"

        asked = client.post(
            f"/api/demandes/{demande_id}/examiner",
            json={
                "decision": "PRECISION_DEMANDEE",
                "questions": [
                    {
                        "question": "Le CRM est-il indispensable dès J1 ?",
                        "champ_vise": "criteres",
                    }
                ],
            },
        )
        assert asked.status_code == 200
        body = asked.json()
        assert body["statut"] == DemandeStatus.PRECISION_DEMANDEE.value
        assert body["est_refusee"] is False
        assert "pas un refus" in body["statut_libelle"].lower()
        question_id = body["precisions"][0]["id"]

        # Nassim répond -> crée v2 sans écraser v1, repasse en EN_EXAMEN_DRH
        _as_user(app, demandes_db["nassim"])
        v2_fiche = _sample_payload(dept_id, justification="Précision : CRM formable en interne.")
        v2_fiche.pop("department_id")
        replied = client.post(
            f"/api/demandes/{demande_id}/repondre-precisions",
            json={
                "reponses": [
                    {"precision_id": question_id, "reponse": "Non, CRM formable en 2 semaines."}
                ],
                "nouvelle_version": v2_fiche,
            },
        )
        assert replied.status_code == 200
        r_body = replied.json()
        assert r_body["statut"] == DemandeStatus.EN_EXAMEN_DRH.value
        assert r_body["version_courante"] == 2
        assert len(r_body["versions"]) == 2
        assert r_body["versions"][0]["locked_at"] is not None
        assert r_body["precisions"][0]["reponse"] == "Non, CRM formable en 2 semaines."

        # DRH valide -> verrouille v2 et passe en OFFRE_EN_PREPARATION
        _as_user(app, demandes_db["samira"])
        validated = client.post(
            f"/api/demandes/{demande_id}/examiner",
            json={"decision": "VALIDER"},
        )
        assert validated.status_code == 200
        assert validated.json()["statut"] == DemandeStatus.OFFRE_EN_PREPARATION.value
        v2_id = validated.json()["versions"][1]["id"]
        assert validated.json()["versions"][1]["locked_at"] is not None

        # Post-validation : création d'une v3 immuable sans modifier v1/v2
        v3_payload = dict(v2_fiche)
        v3_payload["nb_postes"] = 4
        v3_payload["lieux"] = [
            {"wilaya": "Oran", "nb_postes": 2},
            {"wilaya": "Tlemcen", "nb_postes": 2},
        ]
        v3_payload["motif_modification"] = "Extension d'un poste à Tlemcen validée par DG."
        v3 = client.post(f"/api/demandes/{demande_id}/versions", json=v3_payload)
        assert v3.status_code == 201
        assert v3.json()["version_courante"] == 3
        assert len(v3.json()["versions"]) == 3
        assert v3.json()["versions"][1]["nb_postes"] == 3
        assert v3.json()["versions"][2]["nb_postes"] == 4
        assert v3.json()["versions"][2]["locked_at"] is not None

    # Vérification trigger PostgreSQL : impossible d'altérer une version figée ni ses critères
    with Session(get_engine()) as session:
        with pytest.raises(DBAPIError, match="immuable"):
            session.execute(
                text("UPDATE fiche_versions SET intitule = 'hack' WHERE id = :id"),
                {"id": v2_id},
            )
        session.rollback()
        with pytest.raises(DBAPIError, match="immuable"):
            session.execute(
                text("UPDATE demande_criteria SET libelle = 'hack' WHERE fiche_version_id = :id"),
                {"id": v2_id},
            )
        session.rollback()

        # Vérification journal d'audit complet
        actions = [
            row.action
            for row in session.exec(
                select(AuditLog).where(AuditLog.demande_id == demande_id).order_by(col(AuditLog.id))
            ).all()
        ]
        assert actions == [
            "demande.creer",
            "demande.soumettre",
            "demande.demander_precision",
            "demande.repondre_precisions",
            "demande.valider",
            "demande.nouvelle_version",
        ]


def test_rg_09_refusal_requires_motif_and_is_terminal(
    app: FastAPI, demandes_db: dict[str, Any]
) -> None:
    dept_id = demandes_db["department_id"]
    with TestClient(app) as client:
        _as_user(app, demandes_db["nassim"])
        created = client.post(
            "/api/demandes",
            json=_sample_payload(dept_id, soumettre_immediatement=True),
        )
        assert created.status_code == 201
        demande_id = created.json()["id"]

        _as_user(app, demandes_db["samira"])
        assert (
            client.post(
                f"/api/demandes/{demande_id}/examiner",
                json={"decision": "REFUSER", "motif": "   "},
            ).status_code
            == 422
        )

        refused = client.post(
            f"/api/demandes/{demande_id}/examiner",
            json={"decision": "REFUSER", "motif": "Budget gelé sur le trimestre."},
        )
        assert refused.status_code == 200
        assert refused.json()["statut"] == DemandeStatus.REFUSEE.value
        assert refused.json()["est_refusee"] is True

        # État définitif : nouvel examen refusé (409)
        assert (
            client.post(
                f"/api/demandes/{demande_id}/examiner",
                json={"decision": "VALIDER"},
            ).status_code
            == 409
        )


def test_rg_31_manager_isolation_and_evaluator_forbidden(
    app: FastAPI, demandes_db: dict[str, Any]
) -> None:
    dept_id = demandes_db["department_id"]
    with TestClient(app) as client:
        _as_user(app, demandes_db["nassim"])
        created = client.post("/api/demandes", json=_sample_payload(dept_id))
        assert created.status_code == 201
        demande_id = created.json()["id"]

        # Autre manager : ne voit pas la demande de Nassim
        _as_user(app, demandes_db["other_manager"])
        list_resp = client.get("/api/demandes")
        assert list_resp.status_code == 200
        assert list_resp.json()["total"] == 0
        assert client.get(f"/api/demandes/{demande_id}").status_code == 404
        assert client.get(f"/api/demandes/{demande_id}/versions").status_code == 404

        # Évaluateur opérationnel : 403
        _as_user(app, demandes_db["mehdi"])
        assert client.get("/api/demandes").status_code == 403
        assert client.get(f"/api/demandes/{demande_id}").status_code == 403
