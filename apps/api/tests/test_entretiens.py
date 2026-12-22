"""Tests d'intégration PostgreSQL du module entretiens & disponibilités (BE-08 / issue #9).

Couvre les règles métier RG-19 à RG-22, Option B verrouillée, jetons SHA-256 à usage unique,
cas Sarah (`REPORT_A_TRAITER` + `/contraintes`), cas Mehdi (désistement 5 entretiens +
découpage dispos + reprogrammation + révocation ABAC BE-07), préparation A7/A9, zéro N+1 et RBAC.
"""

import hashlib
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError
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
from recrutement_api.modules.demandes.models import (
    CritereCategorie,
    Demande,
    DemandeCause,
    DemandeCritere,
    DemandeStatus,
    FicheVersion,
    ModeVerification,
)
from recrutement_api.modules.documents import get_accessible_candidature_ids
from recrutement_api.modules.entretiens.models import (
    AvailabilitySlot,
    CandidateSlotToken,
    EvaluationAssignment,
    EvaluationAssignmentStatus,
    StatutEntretien,
    StatutProposedSlot,
)
from recrutement_api.modules.entretiens.ports import (
    InterviewNotificationEvent,
    get_notification_port,
)
from recrutement_api.modules.entretiens.router import get_optional_current_user
from recrutement_api.modules.offres.models import Offre, OffreStatus
from recrutement_api.modules.organisation.models import Competence, Department, UserCompetence


class _SpyNotificationPort:
    def __init__(self) -> None:
        self.events: list[InterviewNotificationEvent] = []

    def send(self, event_item: InterviewNotificationEvent) -> None:
        self.events.append(event_item)


@dataclass
class _SeedEnv:
    drh: AuthenticatedUser
    recruteur: AuthenticatedUser
    manager: AuthenticatedUser
    eval_interne: AuthenticatedUser
    mehdi: AuthenticatedUser
    adel: AuthenticatedUser
    junior_eval: AuthenticatedUser
    sarah_user: AuthenticatedUser
    other_cand_user: AuthenticatedUser
    offre_id: int
    fiche_version_id: int
    demande_id: int
    comp_powerbi_id: int
    comp_sql_id: int
    crit_powerbi_id: int
    crit_sql_id: int
    sarah_candidature_id: int
    extra_candidature_ids: list[int]
    notifier: _SpyNotificationPort


def _to_auth_user(user: User) -> AuthenticatedUser:
    assert user.id is not None
    return AuthenticatedUser(
        id=user.id,
        email=user.email,
        nom=user.nom,
        prenom=user.prenom,
        role=UserRole(user.role),
        department_id=user.department_id,
        actif=user.actif,
    )


def _as_user(app: FastAPI, user: AuthenticatedUser | None) -> None:
    if user is None:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_optional_current_user, None)
        return
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_optional_current_user] = lambda: user


@pytest.fixture
def entretiens_env(app: FastAPI) -> Iterator[tuple[TestClient, _SeedEnv]]:
    engine = get_engine()
    suffix = secrets.token_hex(6)
    notifier = _SpyNotificationPort()

    created_user_ids: list[int] = []
    created_dept_ids: list[int] = []
    created_comp_ids: list[int] = []
    created_demande_ids: list[int] = []
    created_offre_ids: list[int] = []
    created_candidat_ids: list[int] = []
    created_candidature_ids: list[int] = []

    with Session(engine) as session:
        pw_hash = hash_password("TestPass!2026")

        dept = Department(nom=f"Tech & Data {suffix}")
        session.add(dept)
        session.flush()
        assert dept.id is not None
        created_dept_ids.append(dept.id)

        def _make_user(prefix: str, role: UserRole, dept_id: int | None) -> User:
            u = User(
                email=f"{prefix}-{suffix}@doxa.local",
                nom=prefix.capitalize(),
                prenom="Test",
                role=role.value,
                department_id=dept_id,
                password_hash=pw_hash,
                actif=True,
            )
            session.add(u)
            session.flush()
            assert u.id is not None
            created_user_ids.append(u.id)
            return u

        drh_u = _make_user("samira", UserRole.DRH, None)
        recruteur_u = _make_user("ines", UserRole.RECRUTEUR, None)
        manager_u = _make_user("nassim", UserRole.MANAGER, dept.id)
        eval_int_u = _make_user("coord", UserRole.EVALUATEUR_INTERNE, None)
        mehdi_u = _make_user("mehdi", UserRole.EVALUATEUR, dept.id)
        adel_u = _make_user("adel", UserRole.EVALUATEUR, dept.id)
        junior_u = _make_user("junior", UserRole.EVALUATEUR, dept.id)
        sarah_u = _make_user("sarah", UserRole.CANDIDAT, None)
        other_cand_u = _make_user("youssef", UserRole.CANDIDAT, None)

        comp_pbi = Competence(libelle=f"Power BI {suffix}", categorie="data")
        comp_sql = Competence(libelle=f"SQL Avancé {suffix}", categorie="data")
        session.add(comp_pbi)
        session.add(comp_sql)
        session.flush()
        assert comp_pbi.id is not None
        assert comp_sql.id is not None
        created_comp_ids.extend([comp_pbi.id, comp_sql.id])

        assert mehdi_u.id is not None
        assert adel_u.id is not None
        assert junior_u.id is not None
        assert manager_u.id is not None
        assert recruteur_u.id is not None

        # Mehdi & Adel sont compétents (>= 4) ; Junior a niveau 3 (insuffisant RG-19).
        session.add(UserCompetence(user_id=mehdi_u.id, competence_id=comp_pbi.id, niveau=5))
        session.add(UserCompetence(user_id=mehdi_u.id, competence_id=comp_sql.id, niveau=4))
        session.add(UserCompetence(user_id=adel_u.id, competence_id=comp_pbi.id, niveau=4))
        session.add(UserCompetence(user_id=adel_u.id, competence_id=comp_sql.id, niveau=5))
        session.add(UserCompetence(user_id=junior_u.id, competence_id=comp_pbi.id, niveau=3))

        demande = Demande(
            department_id=dept.id,
            manager_id=manager_u.id,
            statut=DemandeStatus.OFFRE_EN_PREPARATION.value,
            version_courante=1,
        )
        session.add(demande)
        session.flush()
        assert demande.id is not None
        created_demande_ids.append(demande.id)

        fv = FicheVersion(
            demande_id=demande.id,
            numero=1,
            cause=DemandeCause.CREATION_POSTE.value,
            justification="Renforcement équipe Data.",
            intitule=f"Data Analyst {suffix}",
            missions="Tableaux de bord Power BI et modélisation SQL.",
            responsabilites="Restitution métier.",
            nb_postes=2,
            experience_min_mois=24,
            author_id=manager_u.id,
            locked_at=None,
        )
        session.add(fv)
        session.flush()
        assert fv.id is not None

        crit_pbi = DemandeCritere(
            fiche_version_id=fv.id,
            libelle="Maîtrise Power BI",
            competence_id=comp_pbi.id,
            categorie=CritereCategorie.INDISPENSABLE.value,
            rang=1,
            poids=60,
            mode_verification=ModeVerification.ENTRETIEN.value,
        )
        crit_sql = DemandeCritere(
            fiche_version_id=fv.id,
            libelle="Requêtage SQL analytique",
            competence_id=comp_sql.id,
            categorie=CritereCategorie.INDISPENSABLE.value,
            rang=2,
            poids=40,
            mode_verification=ModeVerification.TEST.value,
        )
        session.add(crit_pbi)
        session.add(crit_sql)
        session.flush()
        assert crit_pbi.id is not None
        assert crit_sql.id is not None

        fv.locked_at = datetime.now(UTC)
        session.add(fv)
        session.flush()

        offre = Offre(
            demande_id=demande.id,
            recruteur_id=recruteur_u.id,
            fiche_version_id=fv.id,
            statut=OffreStatus.EN_EVALUATION.value,
            version_courante=1,
        )
        session.add(offre)
        session.flush()
        assert offre.id is not None
        created_offre_ids.append(offre.id)

        def _make_candidature(tag: str, linked_user_id: int | None) -> int:
            cand_person = Candidat(
                user_id=linked_user_id,
                email=f"cand-{tag}-{suffix}@example.com",
                nom=f"Nom{tag}",
                prenom=f"Prenom{tag}",
            )
            session.add(cand_person)
            session.flush()
            assert cand_person.id is not None
            created_candidat_ids.append(cand_person.id)

            candidature = Candidature(
                candidat_id=cand_person.id,
                offre_id=offre.id,
                canal_source=CanalSource.PLATEFORME.value,
                statut=StatutCandidature.PRESELECTIONNEE.value,
            )
            session.add(candidature)
            session.flush()
            assert candidature.id is not None
            created_candidature_ids.append(candidature.id)
            return candidature.id

        sarah_cid = _make_candidature("sarah", sarah_u.id)
        extra_cids = [
            _make_candidature(f"extra{i}", other_cand_u.id if i == 0 else None) for i in range(6)
        ]

        session.commit()

        seed = _SeedEnv(
            drh=_to_auth_user(drh_u),
            recruteur=_to_auth_user(recruteur_u),
            manager=_to_auth_user(manager_u),
            eval_interne=_to_auth_user(eval_int_u),
            mehdi=_to_auth_user(mehdi_u),
            adel=_to_auth_user(adel_u),
            junior_eval=_to_auth_user(junior_u),
            sarah_user=_to_auth_user(sarah_u),
            other_cand_user=_to_auth_user(other_cand_u),
            offre_id=offre.id,
            fiche_version_id=fv.id,
            demande_id=demande.id,
            comp_powerbi_id=comp_pbi.id,
            comp_sql_id=comp_sql.id,
            crit_powerbi_id=crit_pbi.id,
            crit_sql_id=crit_sql.id,
            sarah_candidature_id=sarah_cid,
            extra_candidature_ids=extra_cids,
            notifier=notifier,
        )

    app.dependency_overrides[get_notification_port] = lambda: notifier
    try:
        with TestClient(app) as client:
            yield client, seed
    finally:
        app.dependency_overrides.clear()
        with Session(engine) as cleanup:
            conn = cleanup.connection()
            if created_candidature_ids:
                conn.execute(
                    text("DELETE FROM entretiens WHERE candidature_id = ANY(:ids)"),
                    {"ids": created_candidature_ids},
                )
                conn.execute(
                    text("DELETE FROM candidatures WHERE id = ANY(:ids)"),
                    {"ids": created_candidature_ids},
                )
            if created_candidat_ids:
                conn.execute(
                    text("DELETE FROM candidats WHERE id = ANY(:ids)"),
                    {"ids": created_candidat_ids},
                )
            if created_user_ids:
                conn.execute(
                    text("DELETE FROM availability_slots WHERE user_id = ANY(:ids)"),
                    {"ids": created_user_ids},
                )
            if created_offre_ids:
                conn.execute(
                    text("DELETE FROM offres WHERE id = ANY(:ids)"),
                    {"ids": created_offre_ids},
                )
            if created_comp_ids:
                conn.execute(
                    text("DELETE FROM user_competences WHERE competence_id = ANY(:ids)"),
                    {"ids": created_comp_ids},
                )
            cleanup.commit()


def _base_tuesday() -> datetime:
    """Retourne un mardi futur fixe à 09:00 UTC pour des tests déterministes."""
    now = datetime.now(UTC).replace(hour=9, minute=0, second=0, microsecond=0)
    days_ahead = (1 - now.weekday()) % 7 + 7
    return now + timedelta(days=days_ahead)


# ---------------------------------------------------------------------------
# RG-19 : Affectation par compétences (niveau >= 4)
# ---------------------------------------------------------------------------


def test_rg_19_competence_evaluateur_niveau_insuffisant_refuse(
    app: FastAPI,
    entretiens_env: tuple[TestClient, _SeedEnv],
) -> None:
    client, seed = entretiens_env
    _as_user(app, seed.eval_interne)
    t0 = _base_tuesday()

    # Junior a niveau 3 (< 4) sur Power BI -> rejet 422
    resp_low = client.post(
        "/api/entretiens",
        json={
            "candidature_id": seed.sarah_candidature_id,
            "type": "technique",
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.local/rg19",
            "debut": t0.isoformat(),
            "fin": (t0 + timedelta(minutes=45)).isoformat(),
            "assignments": [
                {
                    "evaluator_id": seed.junior_eval.id,
                    "critere_ids": [seed.crit_powerbi_id],
                }
            ],
        },
    )
    assert resp_low.status_code == 422
    assert resp_low.json()["detail"]["code"] == "EVALUATOR_COMPETENCE_INSUFFICIENT"

    # Un candidat ou recruteur ne peut pas être assigné comme évaluateur -> 422
    resp_bad_role = client.post(
        "/api/entretiens",
        json={
            "candidature_id": seed.sarah_candidature_id,
            "type": "technique",
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.local/rg19-role",
            "debut": t0.isoformat(),
            "fin": (t0 + timedelta(minutes=45)).isoformat(),
            "assignments": [
                {
                    "evaluator_id": seed.recruteur.id,
                    "critere_ids": [seed.crit_powerbi_id],
                }
            ],
        },
    )
    assert resp_bad_role.status_code == 422
    assert resp_bad_role.json()["detail"]["code"] == "INVALID_EVALUATOR"

    # Mehdi a niveau 5 sur Power BI et 4 sur SQL -> 201 Created
    resp_ok = client.post(
        "/api/entretiens",
        json={
            "candidature_id": seed.sarah_candidature_id,
            "type": "technique",
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.local/rg19-ok",
            "debut": t0.isoformat(),
            "fin": (t0 + timedelta(minutes=45)).isoformat(),
            "assignments": [
                {
                    "evaluator_id": seed.mehdi.id,
                    "critere_ids": [seed.crit_powerbi_id, seed.crit_sql_id],
                }
            ],
        },
    )
    assert resp_ok.status_code == 201
    body = resp_ok.json()
    assert body["statut"] == StatutEntretien.PROPOSE.value
    assert body["assignments"][0]["evaluator_id"] == seed.mehdi.id
    assert body["assignments"][0]["critere_ids"] == [seed.crit_powerbi_id, seed.crit_sql_id]


# ---------------------------------------------------------------------------
# RG-20 : Anti-chevauchement disponibilités & planning évaluateur (409)
# ---------------------------------------------------------------------------


def test_rg_20_anti_chevauchement_disponibilites_et_entretiens(
    app: FastAPI,
    entretiens_env: tuple[TestClient, _SeedEnv],
) -> None:
    client, seed = entretiens_env
    t0 = _base_tuesday()

    # 1. Mehdi déclare 09:00-11:00 puis un créneau contigu 11:00-13:00 (autorisé)
    _as_user(app, seed.mehdi)
    r1 = client.post(
        "/api/disponibilites",
        json={
            "debut": t0.isoformat(),
            "fin": (t0 + timedelta(hours=2)).isoformat(),
            "disponible": True,
        },
    )
    assert r1.status_code == 201
    slot_1_id = r1.json()["id"]

    r_adj = client.post(
        "/api/disponibilites",
        json={
            "debut": (t0 + timedelta(hours=2)).isoformat(),
            "fin": (t0 + timedelta(hours=4)).isoformat(),
            "disponible": True,
        },
    )
    assert r_adj.status_code == 201

    # 2. Chevauchement partiel 10:30-11:30 -> 409 Conflict
    r_overlap = client.post(
        "/api/disponibilites",
        json={
            "debut": (t0 + timedelta(hours=1, minutes=30)).isoformat(),
            "fin": (t0 + timedelta(hours=2, minutes=30)).isoformat(),
            "disponible": True,
        },
    )
    assert r_overlap.status_code == 409
    assert r_overlap.json()["detail"]["code"] == "AVAILABILITY_OVERLAP"

    # 3. Vérification de la contrainte PostgreSQL EXCLUDE USING gist directement en base
    with Session(get_engine()) as session:
        session.add(
            AvailabilitySlot(
                user_id=seed.mehdi.id,
                debut=t0 + timedelta(minutes=30),
                fin=t0 + timedelta(hours=1, minutes=30),
                disponible=True,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    # 4. Un autre évaluateur (Adel) ne peut pas supprimer la dispo de Mehdi -> 403
    _as_user(app, seed.adel)
    assert client.delete(f"/api/disponibilites/{slot_1_id}").status_code == 403

    # Mehdi supprime sa propre dispo -> 204
    _as_user(app, seed.mehdi)
    assert client.delete(f"/api/disponibilites/{slot_1_id}").status_code == 204

    # 5. Mehdi déclare une indisponibilité 15:00-16:00
    r_unavail = client.post(
        "/api/disponibilites",
        json={
            "debut": (t0 + timedelta(hours=6)).isoformat(),
            "fin": (t0 + timedelta(hours=7)).isoformat(),
            "disponible": False,
        },
    )
    assert r_unavail.status_code == 201

    # 6. Planification de deux entretiens qui se chevauchent pour Mehdi -> 409 Conflict
    _as_user(app, seed.eval_interne)
    ent1 = client.post(
        "/api/entretiens",
        json={
            "candidature_id": seed.sarah_candidature_id,
            "type": "technique",
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.local/e1",
            "debut": (t0 + timedelta(hours=2)).isoformat(),
            "fin": (t0 + timedelta(hours=3)).isoformat(),
            "auto_generate_slots": False,
            "assignments": [{"evaluator_id": seed.mehdi.id, "critere_ids": [seed.crit_powerbi_id]}],
        },
    )
    assert ent1.status_code == 201

    ent_conflict = client.post(
        "/api/entretiens",
        json={
            "candidature_id": seed.extra_candidature_ids[0],
            "type": "technique",
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.local/e2",
            "debut": (t0 + timedelta(hours=2, minutes=30)).isoformat(),
            "fin": (t0 + timedelta(hours=3, minutes=30)).isoformat(),
            "auto_generate_slots": False,
            "assignments": [{"evaluator_id": seed.mehdi.id, "critere_ids": [seed.crit_powerbi_id]}],
        },
    )
    assert ent_conflict.status_code == 409
    assert ent_conflict.json()["detail"]["code"] == "EVALUATOR_SCHEDULE_CONFLICT"

    # 7. Entretien sur la plage d'indisponibilité de Mehdi (15:00-16:00) -> 409 Conflict
    ent_unavail = client.post(
        "/api/entretiens",
        json={
            "candidature_id": seed.extra_candidature_ids[0],
            "type": "technique",
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.local/e3",
            "debut": (t0 + timedelta(hours=6)).isoformat(),
            "fin": (t0 + timedelta(hours=7)).isoformat(),
            "auto_generate_slots": False,
            "assignments": [{"evaluator_id": seed.mehdi.id, "critere_ids": [seed.crit_powerbi_id]}],
        },
    )
    assert ent_unavail.status_code == 409
    assert ent_unavail.json()["detail"]["code"] == "EVALUATOR_UNAVAILABLE"


# ---------------------------------------------------------------------------
# RG-21 : Option B verrouillée, génération auto 2..4 plages & jeton email SHA-256
# ---------------------------------------------------------------------------


def test_rg_21_option_b_verrouillee_plages_auto_jeton_sha256_et_rejet_date_libre(
    app: FastAPI,
    entretiens_env: tuple[TestClient, _SeedEnv],
) -> None:
    client, seed = entretiens_env
    t0 = _base_tuesday()

    # Mehdi ouvre une journée complète 09:00-14:00 -> doit auto-générer 4 plages de 60 min
    _as_user(app, seed.mehdi)
    assert (
        client.post(
            "/api/disponibilites",
            json={
                "debut": t0.isoformat(),
                "fin": (t0 + timedelta(hours=5)).isoformat(),
                "disponible": True,
            },
        ).status_code
        == 201
    )

    _as_user(app, seed.eval_interne)
    created = client.post(
        "/api/entretiens",
        json={
            "candidature_id": seed.sarah_candidature_id,
            "type": "technique",
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.local/sarah",
            "debut": t0.isoformat(),
            "fin": (t0 + timedelta(hours=1)).isoformat(),
            "consignes_candidat": "Préparez un cas Power BI.",
            "assignments": [{"evaluator_id": seed.mehdi.id, "critere_ids": [seed.crit_powerbi_id]}],
        },
    )
    assert created.status_code == 201
    data = created.json()
    entretien_id = data["id"]
    raw_token = data["candidate_slot_token"]
    assert raw_token is not None
    assert len(raw_token) >= 32
    assert 2 <= len(data["proposed_slots"]) <= 4
    assert data["proposed_slots"][0]["is_primary"] is True

    # Vérifie que le token brut n'est JAMAIS stocké en clair (SHA-256 uniquement)
    expected_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    with Session(get_engine()) as session:
        token_row = session.exec(
            select(CandidateSlotToken).where(CandidateSlotToken.entretien_id == entretien_id)
        ).one()
        assert token_row.token_hash == expected_hash
        assert token_row.token_hash != raw_token
        assert token_row.used_at is None

    # Option B : aucune saisie de date/heure libre autorisée -> 422 strict
    _as_user(app, None)
    for bad_payload in (
        {"action": "CHOISIR_PLAGE", "debut": (t0 + timedelta(days=2)).isoformat()},
        {"action": "CONFIRMER", "date_libre": "2027-01-10T10:00:00Z", "token": raw_token},
        {"action": "CHOISIR_PLAGE", "proposed_slot_id": 9999999, "token": raw_token},
    ):
        resp_bad = client.post(
            f"/api/entretiens/{entretien_id}/candidat-reponse",
            json=bad_payload,
        )
        assert resp_bad.status_code == 422

    # Sans JWT ni token -> 401 fail-closed
    assert (
        client.post(
            f"/api/entretiens/{entretien_id}/candidat-reponse",
            json={"action": "CONFIRMER"},
        ).status_code
        == 401
    )

    # Token invalide -> 401
    assert (
        client.post(
            f"/api/entretiens/{entretien_id}/candidat-reponse",
            json={"action": "CONFIRMER", "token": "invalid-token-0123456789abcdef"},
        ).status_code
        == 401
    )

    # Un autre candidat (Youssef) avec JWT ne peut pas répondre pour Sarah -> 403
    _as_user(app, seed.other_cand_user)
    assert (
        client.post(
            f"/api/entretiens/{entretien_id}/candidat-reponse",
            json={"action": "CONFIRMER"},
        ).status_code
        == 403
    )

    # Sarah choisit la 2e plage proposée via le lien email sécurisé (sans JWT !)
    _as_user(app, None)
    alt_slot = data["proposed_slots"][1]
    resp_choose = client.post(
        f"/api/entretiens/{entretien_id}/candidat-reponse",
        json={
            "action": "CHOISIR_PLAGE",
            "proposed_slot_id": alt_slot["id"],
            "token": raw_token,
        },
    )
    assert resp_choose.status_code == 200
    chosen_body = resp_choose.json()
    assert chosen_body["statut"] == StatutEntretien.CONFIRME.value
    assert chosen_body["debut"] == alt_slot["debut"]
    assert chosen_body["fin"] == alt_slot["fin"]
    accepted_slots = [
        s for s in chosen_body["proposed_slots"] if s["statut"] == StatutProposedSlot.ACCEPTE.value
    ]
    assert len(accepted_slots) == 1
    assert accepted_slots[0]["id"] == alt_slot["id"]

    # Notification changement de plage contient explicitement l'ancien ET le nouveau créneau
    change_events = [
        e for e in seed.notifier.events if e.event_type == "entretien.changement_plage"
    ]
    assert len(change_events) == 1
    assert change_events[0].old_debut == t0
    assert change_events[0].new_debut == datetime.fromisoformat(alt_slot["debut"])

    # Rejeu du jeton déjà consommé -> 401 SLOT_TOKEN_ALREADY_USED
    resp_replay = client.post(
        f"/api/entretiens/{entretien_id}/candidat-reponse",
        json={"action": "CONFIRMER", "token": raw_token},
    )
    assert resp_replay.status_code == 401
    assert resp_replay.json()["detail"]["code"] == "SLOT_TOKEN_ALREADY_USED"

    # Test expiration de jeton sur un 2e entretien -> 401 SLOT_TOKEN_EXPIRED
    _as_user(app, seed.eval_interne)
    ent2 = client.post(
        "/api/entretiens",
        json={
            "candidature_id": seed.extra_candidature_ids[0],
            "type": "rh",
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.local/exp",
            "debut": (t0 + timedelta(days=1)).isoformat(),
            "fin": (t0 + timedelta(days=1, hours=1)).isoformat(),
            "auto_generate_slots": False,
            "assignments": [{"evaluator_id": seed.adel.id, "critere_ids": [seed.crit_sql_id]}],
        },
    )
    assert ent2.status_code == 201
    ent2_id = ent2.json()["id"]
    ent2_token = ent2.json()["candidate_slot_token"]

    with Session(get_engine()) as session:
        tok = session.exec(
            select(CandidateSlotToken).where(CandidateSlotToken.entretien_id == ent2_id)
        ).one()
        tok.expires_at = datetime.now(UTC) - timedelta(minutes=5)
        session.add(tok)
        session.commit()

    _as_user(app, None)
    resp_exp = client.post(
        f"/api/entretiens/{ent2_id}/candidat-reponse",
        json={"action": "CONFIRMER", "token": ent2_token},
    )
    assert resp_exp.status_code == 401
    assert resp_exp.json()["detail"]["code"] == "SLOT_TOKEN_EXPIRED"


def test_rg_21_cas_sarah_aucune_plage_report_a_traiter_et_contraintes_a7(
    app: FastAPI,
    entretiens_env: tuple[TestClient, _SeedEnv],
) -> None:
    client, seed = entretiens_env
    t0 = _base_tuesday()

    _as_user(app, seed.eval_interne)
    created = client.post(
        "/api/entretiens",
        json={
            "candidature_id": seed.sarah_candidature_id,
            "type": "manager",
            "modalite": "presentiel",
            "lieu_ou_lien": "Salle Atlas - Siège Doxa",
            "debut": t0.isoformat(),
            "fin": (t0 + timedelta(hours=1)).isoformat(),
            "proposed_slots": [
                {
                    "debut": t0.isoformat(),
                    "fin": (t0 + timedelta(hours=1)).isoformat(),
                    "is_primary": True,
                },
                {
                    "debut": (t0 + timedelta(hours=2)).isoformat(),
                    "fin": (t0 + timedelta(hours=3)).isoformat(),
                },
            ],
            "assignments": [{"evaluator_id": seed.adel.id, "critere_ids": [seed.crit_powerbi_id]}],
        },
    )
    assert created.status_code == 201
    entretien_id = created.json()["id"]

    # Sarah (via JWT candidat) clique "Aucune plage ne convient"
    _as_user(app, seed.sarah_user)
    resp = client.post(
        f"/api/entretiens/{entretien_id}/candidat-reponse",
        json={
            "action": "AUCUNE_PLAGE",
            "commentaire": "Indisponible le mardi, disponible jeudi matin.",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["statut"] == StatutEntretien.REPORT_A_TRAITER.value
    assert all(s["statut"] == StatutProposedSlot.REFUSE.value for s in body["proposed_slots"])

    # La candidature est synchronisée en REPORT_A_TRAITER et l'audit est écrit
    with Session(get_engine()) as session:
        cand = session.get(Candidature, seed.sarah_candidature_id)
        assert cand is not None
        assert cand.statut == StatutCandidature.REPORT_A_TRAITER.value

        audit_row = session.exec(
            select(AuditLog).where(
                AuditLog.entity_type == "entretien",
                AuditLog.entity_id == entretien_id,
                AuditLog.action == "entretien.candidat_report_demande",
            )
        ).first()
        assert audit_row is not None
        assert audit_row.new_status == StatutEntretien.REPORT_A_TRAITER.value

    # Agent A7 / Évaluateur interne consulte GET /api/candidatures/{id}/contraintes
    _as_user(app, seed.eval_interne)
    contraintes = client.get(f"/api/candidatures/{seed.sarah_candidature_id}/contraintes")
    assert contraintes.status_code == 200
    c_body = contraintes.json()
    assert c_body["has_pending_report"] is True
    assert c_body["statut_candidature"] == StatutCandidature.REPORT_A_TRAITER.value
    assert len(c_body["plages_refusees"]) == 2
    assert "jeudi matin" in c_body["commentaires_candidat"][0]


# ---------------------------------------------------------------------------
# RG-22 : Désistement d'urgence (cas Mehdi 5 entretiens) + Reprogrammation + ABAC
# ---------------------------------------------------------------------------


def test_rg_22_cas_mehdi_desistement_5_entretiens_reprogrammation_et_revocation_abac(
    app: FastAPI,
    entretiens_env: tuple[TestClient, _SeedEnv],
) -> None:
    client, seed = entretiens_env
    t0 = _base_tuesday()  # 09:00 UTC

    # 1. Mehdi déclare toute la journée de mardi 09:00-18:00 disponible
    _as_user(app, seed.mehdi)
    assert (
        client.post(
            "/api/disponibilites",
            json={
                "debut": t0.isoformat(),
                "fin": (t0 + timedelta(hours=9)).isoformat(),
                "disponible": True,
            },
        ).status_code
        == 201
    )

    # 2. Planifier 1 entretien mardi matin + 5 entretiens mardi après-midi (13:30..17:45)
    _as_user(app, seed.eval_interne)
    morning = client.post(
        "/api/entretiens",
        json={
            "candidature_id": seed.sarah_candidature_id,
            "type": "technique",
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.local/morning",
            "debut": (t0 + timedelta(hours=1)).isoformat(),
            "fin": (t0 + timedelta(hours=1, minutes=45)).isoformat(),
            "auto_generate_slots": False,
            "assignments": [{"evaluator_id": seed.mehdi.id, "critere_ids": [seed.crit_powerbi_id]}],
        },
    )
    assert morning.status_code == 201
    morning_id = morning.json()["id"]

    afternoon_ids: list[int] = []
    for idx in range(5):
        start = t0 + timedelta(hours=4, minutes=30 + idx * 45)
        end = start + timedelta(minutes=45)
        resp = client.post(
            "/api/entretiens",
            json={
                "candidature_id": seed.extra_candidature_ids[idx],
                "type": "technique",
                "modalite": "visio",
                "lieu_ou_lien": f"https://meet.doxa.local/pm-{idx}",
                "debut": start.isoformat(),
                "fin": end.isoformat(),
                "auto_generate_slots": False,
                "assignments": [
                    {"evaluator_id": seed.mehdi.id, "critere_ids": [seed.crit_powerbi_id]}
                ],
            },
        )
        assert resp.status_code == 201
        afternoon_ids.append(resp.json()["id"])

    # Avant désistement, Mehdi a accès ABAC aux 6 candidatures
    with Session(get_engine()) as session:
        accessible_before = set(get_accessible_candidature_ids(session, seed.mehdi))
        assert seed.sarah_candidature_id in accessible_before
        for cid in seed.extra_candidature_ids[:5]:
            assert cid in accessible_before

    # 3. Mehdi déclare un désistement d'urgence mardi après-midi 13:00-18:00
    _as_user(app, seed.mehdi)
    desist = client.post(
        "/api/entretiens/desistement",
        json={
            "debut": (t0 + timedelta(hours=4)).isoformat(),
            "fin": (t0 + timedelta(hours=9)).isoformat(),
            "motif": "Urgence familiale mardi après-midi",
        },
    )
    assert desist.status_code == 200
    d_body = desist.json()
    assert d_body["impacted_count"] == 5
    assert [item["entretien_id"] for item in d_body["impacted_entretiens"]] == afternoon_ids
    assert all(
        item["new_statut"] == StatutEntretien.REPORT_A_TRAITER.value
        for item in d_body["impacted_entretiens"]
    )

    # Découpage propre des disponibilités : 09:00-13:00 disponible + 13:00-18:00 indisponible
    dispos = client.get("/api/disponibilites").json()["items"]
    assert len(dispos) == 2
    assert dispos[0]["disponible"] is True
    assert datetime.fromisoformat(dispos[0]["fin"]) == t0 + timedelta(hours=4)
    assert dispos[1]["disponible"] is False
    assert datetime.fromisoformat(dispos[1]["debut"]) == t0 + timedelta(hours=4)

    # Révocation ABAC immédiate (anti-faille Mehdi BE-07) : 5 candidatures retirées, matin intact
    with Session(get_engine()) as session:
        accessible_after = set(get_accessible_candidature_ids(session, seed.mehdi))
        assert seed.sarah_candidature_id in accessible_after
        for cid in seed.extra_candidature_ids[:5]:
            assert cid not in accessible_after

        # 5 événements audit écrits pour le désistement
        desist_audits = session.exec(
            select(AuditLog).where(
                AuditLog.action == "entretien.desistement_evaluateur",
                col(AuditLog.entity_id).in_(afternoon_ids),
            )
        ).all()
        assert len(desist_audits) == 5

    # 5 notifications d'urgence envoyées aux candidats impactés
    urgent_notifs = [
        e for e in seed.notifier.events if e.event_type == "entretien.desistement_urgence"
    ]
    assert len(urgent_notifs) == 5

    # 4. Reprogrammation atomique du 1er entretien impacté avec Adel (remplaçant compétent)
    _as_user(app, seed.eval_interne)
    target_eid = afternoon_ids[0]
    new_debut = t0 + timedelta(days=1, hours=2)
    new_fin = new_debut + timedelta(minutes=45)
    reprog = client.post(
        f"/api/entretiens/{target_eid}/reprogrammer",
        json={
            "debut": new_debut.isoformat(),
            "fin": new_fin.isoformat(),
            "motif": "Remplacement de Mehdi par Adel suite désistement",
            "via_ia": True,
            "proposed_slots": [
                {"debut": new_debut.isoformat(), "fin": new_fin.isoformat(), "is_primary": True},
                {
                    "debut": (new_debut + timedelta(hours=2)).isoformat(),
                    "fin": (new_fin + timedelta(hours=2)).isoformat(),
                },
            ],
            "assignments": [{"evaluator_id": seed.adel.id, "critere_ids": [seed.crit_powerbi_id]}],
        },
    )
    assert reprog.status_code == 200
    r_body = reprog.json()
    assert r_body["statut"] == StatutEntretien.REPROGRAMME.value
    assert r_body["candidate_slot_token"] is not None
    assert any(
        a["evaluator_id"] == seed.adel.id
        and a["status"] == EvaluationAssignmentStatus.ASSIGNEE.value
        for a in r_body["assignments"]
    )
    assert any(
        a["evaluator_id"] == seed.mehdi.id
        and a["status"] == EvaluationAssignmentStatus.REVOQUEE.value
        for a in r_body["assignments"]
    )

    # Adel obtient immédiatement l'accès ABAC au dossier reprogrammé
    with Session(get_engine()) as session:
        adel_accessible = set(get_accessible_candidature_ids(session, seed.adel))
        assert seed.extra_candidature_ids[0] in adel_accessible

        reprog_audit = session.exec(
            select(AuditLog).where(
                AuditLog.action == "entretien.reprogramme",
                AuditLog.entity_id == target_eid,
            )
        ).first()
        assert reprog_audit is not None
        assert reprog_audit.via_ia is True
        assert reprog_audit.motif == "Remplacement de Mehdi par Adel suite désistement"

    # 5. Reprogrammation de l'entretien du matin en remplaçant Mehdi par Adel -> Mehdi révoqué ABAC
    reprog_morning = client.post(
        f"/api/entretiens/{morning_id}/reprogrammer",
        json={
            "debut": (t0 + timedelta(days=2)).isoformat(),
            "fin": (t0 + timedelta(days=2, minutes=45)).isoformat(),
            "motif": "Changement d'évaluateur technique",
            "auto_generate_slots": False,
            "assignments": [{"evaluator_id": seed.adel.id, "critere_ids": [seed.crit_powerbi_id]}],
        },
    )
    assert reprog_morning.status_code == 200
    with Session(get_engine()) as session:
        assert seed.sarah_candidature_id not in set(
            get_accessible_candidature_ids(session, seed.mehdi)
        )
        assert seed.sarah_candidature_id in set(get_accessible_candidature_ids(session, seed.adel))

    # 6. Annulation avec motif obligatoire -> ANNULE + affectations REVOQUEE
    cancel_resp = client.post(
        f"/api/entretiens/{morning_id}/annuler",
        json={"motif": "Candidat retiré du processus"},
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["statut"] == StatutEntretien.ANNULE.value
    with Session(get_engine()) as session:
        active_assigns = session.exec(
            select(EvaluationAssignment).where(
                EvaluationAssignment.entretien_id == morning_id,
                col(EvaluationAssignment.status) != EvaluationAssignmentStatus.REVOQUEE.value,
            )
        ).all()
        assert active_assigns == []


# ---------------------------------------------------------------------------
# Préparation A7/A9, filtres, zéro N+1 & matrice RBAC stricte
# ---------------------------------------------------------------------------


def test_preparation_filtres_zero_n_plus_1_et_rbac_strict(
    app: FastAPI,
    entretiens_env: tuple[TestClient, _SeedEnv],
) -> None:
    client, seed = entretiens_env
    t0 = _base_tuesday()

    # Non authentifié -> 401 sur toutes les routes protégées
    _as_user(app, None)
    assert client.get("/api/entretiens").status_code == 401
    assert client.get("/api/disponibilites").status_code == 401
    assert (
        client.get(f"/api/candidatures/{seed.sarah_candidature_id}/contraintes").status_code == 401
    )

    # Recruteur / Candidat / Évaluateur ne peuvent pas planifier d'entretien -> 403
    for forbidden_user in (seed.recruteur, seed.sarah_user, seed.mehdi, seed.manager):
        _as_user(app, forbidden_user)
        r = client.post(
            "/api/entretiens",
            json={
                "candidature_id": seed.sarah_candidature_id,
                "type": "rh",
                "modalite": "visio",
                "lieu_ou_lien": "https://meet.doxa.local/forbidden",
                "debut": t0.isoformat(),
                "fin": (t0 + timedelta(minutes=30)).isoformat(),
                "assignments": [
                    {"evaluator_id": seed.mehdi.id, "critere_ids": [seed.crit_powerbi_id]}
                ],
            },
        )
        assert r.status_code == 403

    # Création de 3 entretiens pour tester filtres, préparation et zéro N+1
    _as_user(app, seed.eval_interne)
    created_ids: list[int] = []
    for idx, (cid, eval_user) in enumerate(
        [
            (seed.sarah_candidature_id, seed.mehdi),
            (seed.extra_candidature_ids[0], seed.adel),
            (seed.extra_candidature_ids[1], seed.mehdi),
        ]
    ):
        start = t0 + timedelta(hours=idx * 2)
        resp = client.post(
            "/api/entretiens",
            json={
                "candidature_id": cid,
                "type": "technique",
                "modalite": "visio",
                "lieu_ou_lien": f"https://meet.doxa.local/list-{idx}",
                "debut": start.isoformat(),
                "fin": (start + timedelta(minutes=45)).isoformat(),
                "auto_generate_slots": False,
                "assignments": [
                    {"evaluator_id": eval_user.id, "critere_ids": [seed.crit_powerbi_id]}
                ],
            },
        )
        assert resp.status_code == 201
        created_ids.append(resp.json()["id"])

    # PUT /api/entretiens/{id}/preparation par évaluateur interne (questions A7 + consignes)
    prep_questions = [
        {"critere_id": seed.crit_powerbi_id, "question": "Décrivez un modèle DAX complexe."}
    ]
    prep_resp = client.put(
        f"/api/entretiens/{created_ids[0]}/preparation",
        json={
            "evaluations": [{"evaluator_id": seed.mehdi.id, "questions_json": prep_questions}],
            "consignes_candidat": "Apporter un exemple de dashboard.",
            "via_ia": True,
        },
    )
    assert prep_resp.status_code == 200
    assert prep_resp.json()["assignments"][0]["questions_json"] == prep_questions
    assert prep_resp.json()["consignes_candidat"] == "Apporter un exemple de dashboard."

    # Mehdi peut mettre à jour ses propres questions (A9), mais pas les consignes candidat -> 403
    _as_user(app, seed.mehdi)
    assert (
        client.put(
            f"/api/entretiens/{created_ids[0]}/preparation",
            json={"consignes_candidat": "Tentative interdite"},
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/entretiens/{created_ids[0]}/preparation",
            json={
                "evaluations": [
                    {
                        "evaluator_id": seed.mehdi.id,
                        "questions_json": [{"question": "Question A9 affinée"}],
                    }
                ]
            },
        ).status_code
        == 200
    )

    # Cloisonnement lecture : Sarah ne voit que son entretien et JAMAIS les questions internes
    _as_user(app, seed.sarah_user)
    sarah_list = client.get("/api/entretiens").json()
    assert sarah_list["total"] == 1
    assert sarah_list["items"][0]["id"] == created_ids[0]
    assert sarah_list["items"][0]["assignments"][0]["questions_json"] == []
    assert client.get(f"/api/entretiens/{created_ids[1]}").status_code == 403

    # Mehdi ne voit que ses 2 entretiens et reçoit 403 sur l'entretien d'Adel
    _as_user(app, seed.mehdi)
    mehdi_list = client.get("/api/entretiens").json()
    assert mehdi_list["total"] == 2
    assert client.get(f"/api/entretiens/{created_ids[1]}").status_code == 403

    # Filtres offre_id, evaluateur_id, date, statut + assertion stricte ZÉRO N+1 (<= 4 SELECT)
    _as_user(app, seed.eval_interne)
    query_count = 0

    def _count_queries(
        _conn: Connection,
        _cursor: object,
        statement: str,
        _params: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        nonlocal query_count
        if statement.lstrip().upper().startswith("SELECT"):
            query_count += 1

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", _count_queries)
    try:
        filtered = client.get(
            "/api/entretiens",
            params={
                "offre_id": seed.offre_id,
                "date": t0.date().isoformat(),
                "statut": StatutEntretien.PROPOSE.value,
            },
        )
    finally:
        event.remove(engine, "before_cursor_execute", _count_queries)

    assert filtered.status_code == 200
    assert filtered.json()["total"] == 3
    assert query_count <= 4
