"""Tests du module offres & stratégie de diffusion (BE-04 / issue #5, Étapes 3 & 4)."""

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
from recrutement_api.modules.candidatures.models import (
    CanalSource,
    Candidat,
    Candidature,
    StatutCandidature,
)
from recrutement_api.modules.demandes import (
    CritereCategorie,
    DemandeStatus,
    ModeVerification,
)
from recrutement_api.modules.offres import (
    CanalDiffusion,
    OffreStatus,
    StrategieStatus,
    validate_strategy_payload,
)
from recrutement_api.modules.offres.errors import OffreValidationError
from recrutement_api.modules.offres.models import Cabinet
from recrutement_api.modules.offres.schemas import DiffusionStrategyCreate
from recrutement_api.modules.organisation.models import Department

# ---------------------------------------------------------------------------
# Tests unitaires (sans base de données)
# ---------------------------------------------------------------------------


def test_cabinet_specialise_conditional_validation_unit() -> None:
    # Sans CABINET_SPECIALISE -> valide sans champs cabinet.
    validate_strategy_payload(
        DiffusionStrategyCreate(
            canaux=[CanalDiffusion.DIFFUSION_INTERNE, CanalDiffusion.PLATEFORME_EMPLOI],
            justification="Diffusion interne et jobboards classiques suffisants.",
        )
    )

    # cabinet_id renseigné sans CABINET_SPECIALISE -> rejeté.
    with pytest.raises(OffreValidationError) as exc_info:
        validate_strategy_payload(
            DiffusionStrategyCreate(
                canaux=[CanalDiffusion.DIFFUSION_INTERNE],
                justification="Diffusion interne uniquement.",
                cabinet_id=1,
            )
        )
    assert exc_info.value.code == "CABINET_CHANNEL_NOT_SELECTED"

    # CABINET_SPECIALISE sans cabinet_id ni cabinet_nom_ou_type -> rejeté (422).
    with pytest.raises(OffreValidationError) as exc_info:
        validate_strategy_payload(
            DiffusionStrategyCreate(
                canaux=[CanalDiffusion.CABINET_SPECIALISE],
                justification="Profil rare Data Architect bancaire.",
                motif_penurie="Moins de 20 profils seniors en Algérie.",
                delai_budget_indicatif="45 jours / 15% salaire annuel",
            )
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "CABINET_INFO_REQUIRED"

    # CABINET_SPECIALISE sans motif_penurie -> rejeté (422).
    with pytest.raises(OffreValidationError) as exc_info:
        validate_strategy_payload(
            DiffusionStrategyCreate(
                canaux=[CanalDiffusion.RESEAUX_PROFESSIONNELS, CanalDiffusion.CABINET_SPECIALISE],
                justification="Recours mixte LinkedIn et chasse directe.",
                cabinet_nom_ou_type="Cabinet chasse Tech & Data",
                delai_budget_indicatif="6 semaines / 400k DZD",
            )
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "MOTIF_PENURIE_REQUIRED"

    # CABINET_SPECIALISE sans delai_budget_indicatif -> rejeté (422).
    with pytest.raises(OffreValidationError) as exc_info:
        validate_strategy_payload(
            DiffusionStrategyCreate(
                canaux=[CanalDiffusion.CABINET_SPECIALISE],
                justification="Profil pénurique.",
                cabinet_id=2,
                motif_penurie="Pénurie marché senior ML.",
            )
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "DELAI_BUDGET_REQUIRED"

    # CABINET_SPECIALISE complet -> valide.
    validate_strategy_payload(
        DiffusionStrategyCreate(
            canaux=[CanalDiffusion.DIFFUSION_INTERNE, CanalDiffusion.CABINET_SPECIALISE],
            justification="Mobilité interne + chasse spécialisée.",
            cabinet_nom_ou_type="Maghreb Executive Search",
            motif_penurie="Compétence bancaire + Power BI senior très rare.",
            delai_budget_indicatif="30 jours / 12% brut annuel",
        )
    )


def test_unauthenticated_offres_endpoints_return_401(client: TestClient) -> None:
    assert client.post("/api/demandes/1/offres", json={}).status_code == 401
    assert client.get("/api/offres").status_code == 401
    assert client.get("/api/offres/1").status_code == 401
    assert client.post("/api/offres/1/versions", json={}).status_code == 401
    assert client.get("/api/offres/1/criteres").status_code == 401
    assert client.post("/api/offres/1/strategie", json={}).status_code == 401
    assert client.post("/api/offres/1/strategie/valider", json={}).status_code == 401
    assert client.get("/api/cabinets").status_code == 401
    assert client.get("/api/canaux/historique").status_code == 401


# ---------------------------------------------------------------------------
# Fixtures PostgreSQL
# ---------------------------------------------------------------------------


@pytest.fixture
def offres_db() -> Iterator[dict[str, Any]]:
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE diffusion_strategies, offre_versions, offres, cabinets, "
                "candidature_transitions, avis_manager, candidatures, candidats, "
                "demande_precisions, demande_criteria, fiche_versions, demandes, "
                "audit_logs, users, departments RESTART IDENTITY CASCADE"
            )
        )

    pw_hash = hash_password(f"Doxa-{secrets.token_urlsafe(12)}!")
    with Session(engine) as session:
        dept_data = Department(nom="Tech & Data", criteres_defaut=[], langues_defaut=["fr", "en"])
        dept_comm = Department(nom="Commercial", criteres_defaut=[], langues_defaut=["fr"])
        session.add_all([dept_data, dept_comm])
        session.flush()
        assert dept_data.id is not None
        assert dept_comm.id is not None

        def _make_user(
            email: str,
            nom: str,
            prenom: str,
            role: UserRole,
            dept_id: int | None = None,
        ) -> User:
            u = User(
                email=email,
                nom=nom,
                prenom=prenom,
                role=role.value,
                department_id=dept_id,
                password_hash=pw_hash,
                actif=True,
            )
            session.add(u)
            session.flush()
            return u

        nassim = _make_user("nassim@doxa.dz", "Manager", "Nassim", UserRole.MANAGER, dept_data.id)
        autre_mgr = _make_user("leila@doxa.dz", "Manager", "Leila", UserRole.MANAGER, dept_comm.id)
        samira = _make_user("samira@doxa.dz", "DRH", "Samira", UserRole.DRH)
        ines = _make_user("ines@doxa.dz", "Recruteur", "Inès", UserRole.RECRUTEUR)
        autre_rec = _make_user("karim@doxa.dz", "Recruteur", "Karim", UserRole.RECRUTEUR)
        eval_int = _make_user("nadia@doxa.dz", "Coord", "Nadia", UserRole.EVALUATEUR_INTERNE)
        mehdi = _make_user("mehdi@doxa.dz", "Expert", "Mehdi", UserRole.EVALUATEUR, dept_data.id)
        sarah = _make_user("sarah@example.dz", "Candidate", "Sarah", UserRole.CANDIDAT)

        cab_alger_data = Cabinet(
            nom="El Djazair Tech Search",
            wilaya="Alger",
            specialites=["Data & IA", "Ingénierie Logicielle", "Banque"],
            contact_email="contact@eldjazair-search.dz",
            missions_realisees=18,
            taux_reussite=Decimal("88.50"),
        )
        cab_alger_top = Cabinet(
            nom="Maghreb Executive Data",
            wilaya="Alger",
            specialites=["Data Science", "Cybersécurité"],
            contact_email="data@maghreb-exec.dz",
            missions_realisees=12,
            taux_reussite=Decimal("94.00"),
        )
        cab_oran_comm = Cabinet(
            nom="Oran Commercial Talents",
            wilaya="Oran",
            specialites=["Commercial", "Relation Client"],
            contact_email="hello@oran-talents.dz",
            missions_realisees=25,
            taux_reussite=Decimal("82.00"),
        )
        session.add_all([cab_alger_data, cab_alger_top, cab_oran_comm])
        session.commit()

        def _auth(u: User) -> AuthenticatedUser:
            assert u.id is not None
            return AuthenticatedUser(
                id=u.id,
                email=u.email,
                nom=u.nom,
                prenom=u.prenom,
                role=UserRole(u.role),
                department_id=u.department_id,
                actif=True,
            )

        assert cab_alger_data.id is not None
        assert cab_alger_top.id is not None
        assert cab_oran_comm.id is not None

        yield {
            "dept_data_id": dept_data.id,
            "dept_comm_id": dept_comm.id,
            "nassim": _auth(nassim),
            "autre_mgr": _auth(autre_mgr),
            "samira": _auth(samira),
            "ines": _auth(ines),
            "autre_rec": _auth(autre_rec),
            "eval_int": _auth(eval_int),
            "mehdi": _auth(mehdi),
            "sarah": _auth(sarah),
            "cab_alger_data_id": cab_alger_data.id,
            "cab_alger_top_id": cab_alger_top.id,
            "cab_oran_comm_id": cab_oran_comm.id,
        }


def _as_user(app: FastAPI, user: AuthenticatedUser) -> None:
    app.dependency_overrides[get_current_user] = lambda: user


def _sample_demande_payload(department_id: int, *, submit: bool = True) -> dict[str, Any]:
    return {
        "department_id": department_id,
        "soumettre_immediatement": submit,
        "cause": "creation_poste",
        "justification": "Renforcement de l'équipe Data sur les projets bancaires critiques.",
        "intitule": "Data Analyst Senior (Banque)",
        "missions": "Concevoir les tableaux de bord Power BI et fiabiliser les modèles SQL.",
        "responsabilites": "Pilotage KPI métier et accompagnement des métiers bancaires.",
        "nb_postes": 2,
        "lieux": [{"wilaya": "Alger", "nb_postes": 2}],
        "experience_min_mois": 36,
        "langues": [{"langue": "fr", "niveau": "courant", "categorie": "INDISPENSABLE"}],
        "type_contrat": "CDI",
        "criteres": [
            {
                "libelle": "Projets Power BI en contexte bancaire",
                "categorie": CritereCategorie.INDISPENSABLE.value,
                "rang": 1,
                "mode_verification": ModeVerification.ENTRETIEN.value,
            },
            {
                "libelle": "SQL avancé & modélisation analytique",
                "categorie": CritereCategorie.INDISPENSABLE.value,
                "rang": 2,
                "mode_verification": ModeVerification.TEST.value,
            },
            {
                "libelle": "Diplôme Bac+5 Data / Statistiques",
                "categorie": CritereCategorie.INDISPENSABLE.value,
                "rang": 3,
                "mode_verification": ModeVerification.CV.value,
            },
            {
                "libelle": "Restitution exécutive comité de direction",
                "categorie": CritereCategorie.FORMABLE.value,
                "rang": 4,
                "mode_verification": ModeVerification.MISE_EN_SITUATION.value,
            },
        ],
    }


def _create_validated_demande(
    app: FastAPI,
    client: TestClient,
    db: dict[str, Any],
    *,
    department_id: int | None = None,
    manager: AuthenticatedUser | None = None,
) -> dict[str, Any]:
    target_mgr = manager or db["nassim"]
    target_dept = department_id or db["dept_data_id"]

    _as_user(app, target_mgr)
    created = client.post("/api/demandes", json=_sample_demande_payload(target_dept, submit=True))
    assert created.status_code == 201
    demande_id = created.json()["id"]

    _as_user(app, db["samira"])
    validated = client.post(
        f"/api/demandes/{demande_id}/examiner",
        json={"decision": "VALIDER"},
    )
    assert validated.status_code == 200
    assert validated.json()["statut"] == DemandeStatus.OFFRE_EN_PREPARATION.value
    return dict(validated.json())


def _sample_offre_payload(fiche_version_id: int | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "intitule": "Data Analyst Senior — Pôle Banque",
        "missions": "Modélisation SQL, tableaux de bord Power BI et suivi risques bancaires.",
        "lieu": "Alger (Hydra)",
        "qualifications": "Bac+5 Data/Stats, 3+ ans sur projets Power BI bancaires.",
        "conditions": "CDI, package attractif, télétravail hybride 2j/semaine.",
        "pieces_requises": ["cv", "lettre", "diplome"],
    }
    if fiche_version_id is not None:
        payload["fiche_version_id"] = fiche_version_id
    return payload


# ---------------------------------------------------------------------------
# Tests d'intégration PostgreSQL
# ---------------------------------------------------------------------------


def test_rg_10_cannot_create_offre_from_non_validated_demande(
    app: FastAPI,
    client: TestClient,
    offres_db: dict[str, Any],
) -> None:
    # 1. Demande en BROUILLON -> rejet 409.
    _as_user(app, offres_db["nassim"])
    draft_resp = client.post(
        "/api/demandes",
        json=_sample_demande_payload(offres_db["dept_data_id"], submit=False),
    )
    assert draft_resp.status_code == 201
    draft_id = draft_resp.json()["id"]

    _as_user(app, offres_db["ines"])
    res_draft = client.post(f"/api/demandes/{draft_id}/offres", json=_sample_offre_payload())
    assert res_draft.status_code == 409
    assert res_draft.json()["detail"]["code"] == "RG_10_DEMANDE_NOT_VALIDATED"

    # 2. Demande EN_EXAMEN_DRH -> rejet 409.
    _as_user(app, offres_db["nassim"])
    assert client.post(f"/api/demandes/{draft_id}/soumettre").status_code == 200

    _as_user(app, offres_db["ines"])
    res_exam = client.post(f"/api/demandes/{draft_id}/offres", json=_sample_offre_payload())
    assert res_exam.status_code == 409
    assert res_exam.json()["detail"]["code"] == "RG_10_DEMANDE_NOT_VALIDATED"

    # 3. Demande PRECISION_DEMANDEE -> rejet 409.
    _as_user(app, offres_db["samira"])
    prec_resp = client.post(
        f"/api/demandes/{draft_id}/examiner",
        json={
            "decision": "PRECISION_DEMANDEE",
            "questions": [
                {"question": "Le budget est-il confirmé ?", "champ_vise": "justification"}
            ],
        },
    )
    assert prec_resp.status_code == 200

    _as_user(app, offres_db["ines"])
    res_prec = client.post(f"/api/demandes/{draft_id}/offres", json=_sample_offre_payload())
    assert res_prec.status_code == 409

    # 4. Demande REFUSEE -> rejet 409.
    _as_user(app, offres_db["nassim"])
    refused_dem = client.post(
        "/api/demandes",
        json=_sample_demande_payload(offres_db["dept_data_id"], submit=True),
    )
    refused_id = refused_dem.json()["id"]
    _as_user(app, offres_db["samira"])
    assert (
        client.post(
            f"/api/demandes/{refused_id}/examiner",
            json={"decision": "REFUSER", "motif": "Gel budgétaire T4."},
        ).status_code
        == 200
    )

    _as_user(app, offres_db["ines"])
    res_refused = client.post(f"/api/demandes/{refused_id}/offres", json=_sample_offre_payload())
    assert res_refused.status_code == 409

    # 5. Demande inexistante -> 404.
    assert (
        client.post("/api/demandes/999999/offres", json=_sample_offre_payload()).status_code == 404
    )

    # 6. Rôle non recruteur (Manager / DRH) -> 403.
    _as_user(app, offres_db["nassim"])
    assert (
        client.post(f"/api/demandes/{draft_id}/offres", json=_sample_offre_payload()).status_code
        == 403
    )


def test_rg_10_create_offre_list_pagination_counts_and_abac(
    app: FastAPI,
    client: TestClient,
    offres_db: dict[str, Any],
) -> None:
    demande = _create_validated_demande(app, client, offres_db)
    demande_id = demande["id"]
    fiche_version_id = demande["versions"][0]["id"]

    # Fiche version d'une autre demande -> rejet 422.
    autre_demande = _create_validated_demande(
        app,
        client,
        offres_db,
        department_id=offres_db["dept_comm_id"],
        manager=offres_db["autre_mgr"],
    )
    autre_fiche_id = autre_demande["versions"][0]["id"]

    _as_user(app, offres_db["ines"])
    bad_fv = client.post(
        f"/api/demandes/{demande_id}/offres",
        json=_sample_offre_payload(fiche_version_id=autre_fiche_id),
    )
    assert bad_fv.status_code == 422
    assert bad_fv.json()["detail"]["code"] == "FICHE_VERSION_MISMATCH"

    # Création valide liée explicitement à fiche_version_id.
    res = client.post(
        f"/api/demandes/{demande_id}/offres",
        json=_sample_offre_payload(fiche_version_id=fiche_version_id),
    )
    assert res.status_code == 201
    offre = res.json()
    assert offre["demande_id"] == demande_id
    assert offre["department_id"] == offres_db["dept_data_id"]
    assert offre["recruteur_id"] == offres_db["ines"].id
    assert offre["fiche_version_id"] == fiche_version_id
    assert offre["statut"] == OffreStatus.OFFRE_EN_PREPARATION.value
    assert offre["version_courante"] == 1
    assert len(offre["versions"]) == 1
    assert offre["current_version"]["pieces_requises"] == ["cv", "lettre", "diplome"]
    assert offre["strategie_courante"] is None

    # Une deuxième offre par un autre recruteur (Karim) sur l'autre demande.
    _as_user(app, offres_db["autre_rec"])
    res2 = client.post(
        f"/api/demandes/{autre_demande['id']}/offres",
        json={
            "intitule": "Chargé de clientèle Oran",
            "missions": "Développement portefeuille PME.",
            "lieu": "Oran",
            "qualifications": "Bac+3 Commerce, permis B.",
            "conditions": "CDI + variable.",
            "pieces_requises": ["cv"],
        },
    )
    assert res2.status_code == 201
    offre2_id = res2.json()["id"]

    # ABAC Recruteur : Inès ne voit que son offre (404 sur celle de Karim).
    _as_user(app, offres_db["ines"])
    list_ines = client.get("/api/offres")
    assert list_ines.status_code == 200
    body_ines = list_ines.json()
    assert body_ines["total"] == 1
    assert body_ines["items"][0]["id"] == offre["id"]
    assert body_ines["counts_by_status"][OffreStatus.OFFRE_EN_PREPARATION.value] == 1
    assert body_ines["counts_by_status"][OffreStatus.OUVERTE_PRESELECTION.value] == 0
    assert client.get(f"/api/offres/{offre2_id}").status_code == 404

    # ABAC Manager : Nassim ne voit que l'offre de sa demande.
    _as_user(app, offres_db["nassim"])
    list_mgr = client.get("/api/offres")
    assert list_mgr.status_code == 200
    assert list_mgr.json()["total"] == 1
    assert list_mgr.json()["items"][0]["demande_id"] == demande_id
    assert client.get(f"/api/offres/{offre2_id}").status_code == 404

    # DRH voit tout + filtre q + pagination.
    _as_user(app, offres_db["samira"])
    list_drh = client.get("/api/offres", params={"limit": 1, "offset": 0})
    assert list_drh.status_code == 200
    assert list_drh.json()["total"] == 2
    assert len(list_drh.json()["items"]) == 1
    assert list_drh.json()["counts_by_status"][OffreStatus.OFFRE_EN_PREPARATION.value] == 2

    search_oran = client.get("/api/offres", params={"q": "Oran"})
    assert search_oran.status_code == 200
    assert search_oran.json()["total"] == 1
    assert search_oran.json()["items"][0]["id"] == offre2_id

    # Candidat interdit (403).
    _as_user(app, offres_db["sarah"])
    assert client.get("/api/offres").status_code == 403
    assert client.get(f"/api/offres/{offre['id']}").status_code == 403


def test_rg_13_offre_versioning_immutable_and_db_trigger(
    app: FastAPI,
    client: TestClient,
    offres_db: dict[str, Any],
) -> None:
    demande = _create_validated_demande(app, client, offres_db)
    fiche_version_id = demande["versions"][0]["id"]

    _as_user(app, offres_db["ines"])
    created = client.post(
        f"/api/demandes/{demande['id']}/offres",
        json=_sample_offre_payload(fiche_version_id=fiche_version_id),
    )
    assert created.status_code == 201
    offre_id = created.json()["id"]
    v1_id = created.json()["versions"][0]["id"]

    # Passe l'offre à OUVERTE_PRESELECTION via proposition + validation DRH.
    prop = client.post(
        f"/api/offres/{offre_id}/strategie",
        json={
            "canaux": [
                CanalDiffusion.DIFFUSION_INTERNE.value,
                CanalDiffusion.PLATEFORME_EMPLOI.value,
            ],
            "justification": "Double diffusion interne et plateforme nationale.",
        },
    )
    assert prop.status_code == 201

    _as_user(app, offres_db["samira"])
    val = client.post(
        f"/api/offres/{offre_id}/strategie/valider",
        json={"decision": "VALIDER"},
    )
    assert val.status_code == 200
    assert val.json()["statut"] == OffreStatus.OUVERTE_PRESELECTION.value

    # Modification sans motif_modification -> 422.
    _as_user(app, offres_db["ines"])
    bad_v2 = client.post(
        f"/api/offres/{offre_id}/versions",
        json={**_sample_offre_payload(fiche_version_id), "motif_modification": "  "},
    )
    assert bad_v2.status_code == 422

    # Création v2 avec motif obligatoire -> v1 conservée intacte, v2 créée.
    v2_resp = client.post(
        f"/api/offres/{offre_id}/versions",
        json={
            **_sample_offre_payload(fiche_version_id),
            "conditions": "CDI, package revu à la hausse + 3j télétravail.",
            "motif_modification": "Ajustement conditions télétravail validé avec le manager.",
        },
    )
    assert v2_resp.status_code == 201
    detail = v2_resp.json()
    assert detail["version_courante"] == 2
    assert len(detail["versions"]) == 2
    assert detail["versions"][0]["id"] == v1_id
    assert detail["versions"][0]["numero"] == 1
    assert detail["versions"][0]["conditions"].startswith("CDI, package attractif")
    assert detail["versions"][1]["numero"] == 2
    assert (
        detail["versions"][1]["motif_modification"]
        == "Ajustement conditions télétravail validé avec le manager."
    )

    # Trigger PostgreSQL empêche toute mutation/suppression directe de offre_versions.
    engine = get_engine()
    with pytest.raises(DBAPIError, match="immuable"), engine.begin() as conn:
        conn.execute(
            text("UPDATE offre_versions SET intitule = 'Piraté' WHERE id = :vid"),
            {"vid": v1_id},
        )
    with pytest.raises(DBAPIError, match="immuable"), engine.begin() as conn:
        conn.execute(text("DELETE FROM offre_versions WHERE id = :vid"), {"vid": v1_id})

    # Audit log tracé avec offre_ouverte=True.
    with Session(engine) as session:
        logs = session.exec(
            select(AuditLog).where(
                AuditLog.offre_id == offre_id, AuditLog.action == "offre.nouvelle_version"
            )
        ).all()
        assert len(logs) == 1
        assert logs[0].motif == "Ajustement conditions télétravail validé avec le manager."
        assert logs[0].metadata_json["offre_ouverte"] is True
        assert logs[0].metadata_json["ancienne_version"] == 1
        assert logs[0].metadata_json["nouvelle_version"] == 2


def test_rg_12_cabinet_conditional_422_and_strategy_roundtrip_audit(
    app: FastAPI,
    client: TestClient,
    offres_db: dict[str, Any],
) -> None:
    demande = _create_validated_demande(app, client, offres_db)
    fiche_version_id = demande["versions"][0]["id"]

    _as_user(app, offres_db["ines"])
    offre_id = client.post(
        f"/api/demandes/{demande['id']}/offres",
        json=_sample_offre_payload(fiche_version_id=fiche_version_id),
    ).json()["id"]

    # 1. CABINET_SPECIALISE incomplet -> 422 côté API.
    missing_penurie = client.post(
        f"/api/offres/{offre_id}/strategie",
        json={
            "canaux": [
                CanalDiffusion.RESEAUX_PROFESSIONNELS.value,
                CanalDiffusion.CABINET_SPECIALISE.value,
            ],
            "justification": "Profil Data bancaire très pénurique.",
            "cabinet_id": offres_db["cab_alger_top_id"],
            "delai_budget_indicatif": "45 jours / 15% annuel",
        },
    )
    assert missing_penurie.status_code == 422
    assert missing_penurie.json()["detail"]["code"] == "MOTIF_PENURIE_REQUIRED"

    missing_budget = client.post(
        f"/api/offres/{offre_id}/strategie",
        json={
            "canaux": [CanalDiffusion.CABINET_SPECIALISE.value],
            "justification": "Chasse directe ciblée.",
            "cabinet_nom_ou_type": "Cabinet chasse spécialisé Data",
            "motif_penurie": "Très peu de seniors Power BI bancaires.",
        },
    )
    assert missing_budget.status_code == 422
    assert missing_budget.json()["detail"]["code"] == "DELAI_BUDGET_REQUIRED"

    unknown_cabinet = client.post(
        f"/api/offres/{offre_id}/strategie",
        json={
            "canaux": [CanalDiffusion.CABINET_SPECIALISE.value],
            "justification": "Chasse directe ciblée.",
            "cabinet_id": 999999,
            "motif_penurie": "Pénurie avérée.",
            "delai_budget_indicatif": "30 jours / 300k DZD",
        },
    )
    assert unknown_cabinet.status_code == 422
    assert unknown_cabinet.json()["detail"]["code"] == "CABINET_NOT_FOUND"

    # 2. Proposition valide avec CABINET_SPECIALISE -> STRATEGIE_A_VALIDER.
    prop1 = client.post(
        f"/api/offres/{offre_id}/strategie",
        json={
            "canaux": [
                CanalDiffusion.DIFFUSION_INTERNE.value,
                CanalDiffusion.CABINET_SPECIALISE.value,
            ],
            "justification": "Mobilité interne combinée à un cabinet spécialisé Data.",
            "cabinet_id": offres_db["cab_alger_top_id"],
            "motif_penurie": "Profil rare Data Analyst avec expérience bancaire prouvée.",
            "delai_budget_indicatif": "45 jours / 14% rémunération annuelle",
        },
    )
    assert prop1.status_code == 201
    p1_data = prop1.json()
    assert p1_data["statut"] == OffreStatus.STRATEGIE_A_VALIDER.value
    assert p1_data["strategie_courante"]["statut"] == StrategieStatus.PROPOSEE.value
    assert p1_data["strategie_courante"]["cabinet_id"] == offres_db["cab_alger_top_id"]
    assert p1_data["strategie_courante"]["cabinet_nom_ou_type"] == "Maghreb Executive Data"

    # Recruteur ne peut pas auto-valider sa stratégie (RG-12 -> 403).
    assert (
        client.post(
            f"/api/offres/{offre_id}/strategie/valider",
            json={"decision": "VALIDER"},
        ).status_code
        == 403
    )

    # 3. DRH demande révision sans motif -> 422.
    _as_user(app, offres_db["samira"])
    bad_rev = client.post(
        f"/api/offres/{offre_id}/strategie/valider",
        json={"decision": "REVISION_STRATEGIE_DEMANDEE"},
    )
    assert bad_rev.status_code == 422
    assert bad_rev.json()["detail"]["code"] == "MOTIF_REVISION_REQUIRED"

    # 4. DRH demande révision avec motif -> REVISION_STRATEGIE_DEMANDEE.
    rev = client.post(
        f"/api/offres/{offre_id}/strategie/valider",
        json={
            "decision": "REVISION_STRATEGIE_DEMANDEE",
            "motif_revision": (
                "Privilégier interne + réseaux professionnels avant d'engager un cabinet."
            ),
        },
    )
    assert rev.status_code == 200
    rev_data = rev.json()
    assert rev_data["statut"] == OffreStatus.REVISION_STRATEGIE_DEMANDEE.value
    assert (
        rev_data["strategie_courante"]["statut"]
        == StrategieStatus.REVISION_STRATEGIE_DEMANDEE.value
    )
    assert (
        rev_data["strategie_courante"]["motif_revision"]
        == "Privilégier interne + réseaux professionnels avant d'engager un cabinet."
    )
    assert rev_data["strategie_courante"]["validee_par"] == offres_db["samira"].id

    # 5. Recruteur ajuste et resoumet -> STRATEGIE_A_VALIDER (2 stratégies dans l'historique).
    _as_user(app, offres_db["ines"])
    prop2 = client.post(
        f"/api/offres/{offre_id}/strategie",
        json={
            "canaux": [
                CanalDiffusion.DIFFUSION_INTERNE.value,
                CanalDiffusion.RESEAUX_PROFESSIONNELS.value,
                CanalDiffusion.PLATEFORME_EMPLOI.value,
            ],
            "justification": "Stratégie révisée sans cabinet en vague 1 conformément à la DRH.",
        },
    )
    assert prop2.status_code == 201
    p2_data = prop2.json()
    assert p2_data["statut"] == OffreStatus.STRATEGIE_A_VALIDER.value
    assert len(p2_data["strategies"]) == 2
    assert p2_data["strategies"][0]["statut"] == StrategieStatus.REVISION_STRATEGIE_DEMANDEE.value
    assert p2_data["strategies"][1]["statut"] == StrategieStatus.PROPOSEE.value

    # 6. DRH valide -> OUVERTE_PRESELECTION.
    _as_user(app, offres_db["samira"])
    val = client.post(
        f"/api/offres/{offre_id}/strategie/valider",
        json={"decision": "VALIDER"},
    )
    assert val.status_code == 200
    val_data = val.json()
    assert val_data["statut"] == OffreStatus.OUVERTE_PRESELECTION.value
    assert val_data["strategie_courante"]["statut"] == StrategieStatus.VALIDEE.value
    assert val_data["strategie_courante"]["validee_par"] == offres_db["samira"].id
    assert val_data["strategie_courante"]["validee_le"] is not None

    # Impossible de revalider une offre déjà ouverte -> 409.
    assert (
        client.post(
            f"/api/offres/{offre_id}/strategie/valider",
            json={"decision": "VALIDER"},
        ).status_code
        == 409
    )

    # 7. Vérification complète de la trace dans audit_logs.
    with Session(get_engine()) as session:
        logs = list(
            session.exec(
                select(AuditLog)
                .where(AuditLog.offre_id == offre_id)
                .order_by(col(AuditLog.id).asc())
            ).all()
        )
        assert [log.action for log in logs] == [
            "offre.creer",
            "offre.strategie.proposer",
            "offre.strategie.demander_revision",
            "offre.strategie.proposer",
            "offre.strategie.valider",
        ]
        assert [(log.old_status, log.new_status) for log in logs] == [
            (None, OffreStatus.OFFRE_EN_PREPARATION.value),
            (OffreStatus.OFFRE_EN_PREPARATION.value, OffreStatus.STRATEGIE_A_VALIDER.value),
            (
                OffreStatus.STRATEGIE_A_VALIDER.value,
                OffreStatus.REVISION_STRATEGIE_DEMANDEE.value,
            ),
            (
                OffreStatus.REVISION_STRATEGIE_DEMANDEE.value,
                OffreStatus.STRATEGIE_A_VALIDER.value,
            ),
            (OffreStatus.STRATEGIE_A_VALIDER.value, OffreStatus.OUVERTE_PRESELECTION.value),
        ]
        assert logs[2].motif == (
            "Privilégier interne + réseaux professionnels avant d'engager un cabinet."
        )
        assert all(log.demande_id == demande["id"] for log in logs)
        assert all(log.fiche_version_id == fiche_version_id for log in logs)


def test_offre_criteres_endpoint_for_a5_and_a7(
    app: FastAPI,
    client: TestClient,
    offres_db: dict[str, Any],
) -> None:
    demande = _create_validated_demande(app, client, offres_db)
    fiche_version_id = demande["versions"][0]["id"]

    _as_user(app, offres_db["ines"])
    offre_id = client.post(
        f"/api/demandes/{demande['id']}/offres",
        json=_sample_offre_payload(fiche_version_id=fiche_version_id),
    ).json()["id"]

    # Tous les critères (A5 Présélection).
    all_res = client.get(f"/api/offres/{offre_id}/criteres")
    assert all_res.status_code == 200
    all_body = all_res.json()
    assert all_body["offre_id"] == offre_id
    assert all_body["fiche_version_id"] == fiche_version_id
    assert all_body["total"] == 4
    assert sum(Decimal(c["poids"]) for c in all_body["criteres"]) == Decimal("100.00")

    # Critères évaluables en entretien (A7 : entretien, test, mise_en_situation — exclut cv).
    _as_user(app, offres_db["eval_int"])
    eval_res = client.get(f"/api/offres/{offre_id}/criteres", params={"evaluable": "1"})
    assert eval_res.status_code == 200
    eval_body = eval_res.json()
    assert eval_body["evaluable_filter"] is True
    assert eval_body["total"] == 3
    assert all(c["evaluable_en_entretien"] is True for c in eval_body["criteres"])
    assert all(c["mode_verification"] != ModeVerification.CV.value for c in eval_body["criteres"])

    # Critères CV uniquement (`evaluable=0`).
    _as_user(app, offres_db["mehdi"])
    cv_res = client.get(f"/api/offres/{offre_id}/criteres", params={"evaluable": "0"})
    assert cv_res.status_code == 200
    assert cv_res.json()["total"] == 1
    assert cv_res.json()["criteres"][0]["mode_verification"] == ModeVerification.CV.value

    # Candidat refusé (403).
    _as_user(app, offres_db["sarah"])
    assert client.get(f"/api/offres/{offre_id}/criteres").status_code == 403


def test_cabinets_and_canaux_historique_endpoints_for_a3(
    app: FastAPI,
    client: TestClient,
    offres_db: dict[str, Any],
) -> None:
    # 1. GET /api/cabinets?specialite=&wilaya= (trié par taux_reussite DESC, missions DESC).
    _as_user(app, offres_db["ines"])
    all_cabs = client.get("/api/cabinets")
    assert all_cabs.status_code == 200
    assert all_cabs.json()["total"] == 3
    assert [c["nom"] for c in all_cabs.json()["items"]] == [
        "Maghreb Executive Data",
        "El Djazair Tech Search",
        "Oran Commercial Talents",
    ]

    filtered_cabs = client.get(
        "/api/cabinets",
        params={"specialite": "data", "wilaya": "alger"},
    )
    assert filtered_cabs.status_code == 200
    assert filtered_cabs.json()["total"] == 2
    assert filtered_cabs.json()["items"][0]["nom"] == "Maghreb Executive Data"

    oran_cabs = client.get("/api/cabinets", params={"wilaya": "oran"})
    assert oran_cabs.status_code == 200
    assert oran_cabs.json()["total"] == 1
    assert oran_cabs.json()["items"][0]["nom"] == "Oran Commercial Talents"

    # Candidat interdit sur /cabinets et /canaux/historique.
    _as_user(app, offres_db["sarah"])
    assert client.get("/api/cabinets").status_code == 403
    assert client.get("/api/canaux/historique").status_code == 403

    # 2. Préparation données pour GET /api/canaux/historique.
    dem_data = _create_validated_demande(
        app, client, offres_db, department_id=offres_db["dept_data_id"]
    )
    _as_user(app, offres_db["ines"])
    offre_data_id = client.post(
        f"/api/demandes/{dem_data['id']}/offres",
        json=_sample_offre_payload(),
    ).json()["id"]
    assert (
        client.post(
            f"/api/offres/{offre_data_id}/strategie",
            json={
                "canaux": [
                    CanalDiffusion.DIFFUSION_INTERNE.value,
                    CanalDiffusion.CABINET_SPECIALISE.value,
                ],
                "justification": "Profil rare Data bancaire.",
                "cabinet_id": offres_db["cab_alger_top_id"],
                "motif_penurie": "Rareté profils seniors.",
                "delai_budget_indicatif": "40 jours / 14%",
            },
        ).status_code
        == 201
    )
    _as_user(app, offres_db["samira"])
    assert (
        client.post(
            f"/api/offres/{offre_data_id}/strategie/valider",
            json={"decision": "VALIDER"},
        ).status_code
        == 200
    )

    # Injecte des candidatures avec provenances diverses pour vérifier les taux calculés.
    with Session(get_engine()) as session:
        c1 = Candidat(email="c1@example.dz", nom="Benali", prenom="Yacine")
        c2 = Candidat(email="c2@example.dz", nom="Kaci", prenom="Amira")
        c3 = Candidat(email="c3@example.dz", nom="Zidane", prenom="Sami")
        session.add_all([c1, c2, c3])
        session.flush()
        assert c1.id is not None
        assert c2.id is not None
        assert c3.id is not None

        session.add_all(
            [
                Candidature(
                    candidat_id=c1.id,
                    offre_id=offre_data_id,
                    canal_source=CanalSource.CABINET.value,
                    statut=StatutCandidature.RETENUE.value,
                ),
                Candidature(
                    candidat_id=c2.id,
                    offre_id=offre_data_id,
                    canal_source=CanalSource.CABINET.value,
                    statut=StatutCandidature.ECARTEE.value,
                ),
                Candidature(
                    candidat_id=c3.id,
                    offre_id=offre_data_id,
                    canal_source=CanalSource.INTERNE.value,
                    statut=StatutCandidature.PRESELECTIONNEE.value,
                ),
            ]
        )
        session.commit()

    _as_user(app, offres_db["ines"])
    hist = client.get(
        "/api/canaux/historique",
        params={"department_id": offres_db["dept_data_id"]},
    )
    assert hist.status_code == 200
    body = hist.json()
    assert body["department_id"] == offres_db["dept_data_id"]
    assert body["total_offres"] == 1
    assert body["total_strategies"] == 1

    by_canal = {item["canal"]: item for item in body["items"]}
    cab_stats = by_canal[CanalDiffusion.CABINET_SPECIALISE.value]
    assert cab_stats["nb_strategies_proposees"] == 1
    assert cab_stats["nb_strategies_validees"] == 1
    assert cab_stats["nb_candidatures"] == 2
    assert cab_stats["nb_preselectionnees"] == 1
    assert cab_stats["nb_retenues"] == 1
    assert Decimal(cab_stats["taux_preselection"]) == Decimal("50.00")
    assert Decimal(cab_stats["taux_embauche"]) == Decimal("50.00")

    interne_stats = by_canal[CanalDiffusion.DIFFUSION_INTERNE.value]
    assert interne_stats["nb_candidatures"] == 1
    assert interne_stats["nb_preselectionnees"] == 1
    assert interne_stats["nb_retenues"] == 0
    assert Decimal(interne_stats["taux_preselection"]) == Decimal("100.00")
    assert Decimal(interne_stats["taux_embauche"]) == Decimal("0.00")

    # Département sans offres -> stats propres à zéro.
    empty_hist = client.get(
        "/api/canaux/historique",
        params={"department_id": offres_db["dept_comm_id"]},
    )
    assert empty_hist.status_code == 200
    assert empty_hist.json()["total_offres"] == 0
    assert empty_hist.json()["total_strategies"] == 0
