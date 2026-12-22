"""Tests d'intégration PostgreSQL des modules evaluations & notifications (BE-09 / issue #10).

Couvre :
- Grilles versionnées (`grille_version_id` figé v1 vs v2, détection de divergence Samira)
- Brouillon privé `PUT /api/entretiens/{id}/evaluation` (UI & copilote A9 sans note)
- Soumission stricte RG-23 `POST /api/entretiens/{id}/evaluation/soumettre` (422 si incomplète)
- Révocation immédiate de l'accès CV ABAC (`GET /api/documents/{id}/download` -> 403 + audit)
- Cloisonnement RBAC/ABAC des grilles (403 non assigné, révoqué, candidat, campagne close)
- 5 templates email obligatoires CDC §3.3 (français clair, XSS/CRLF safe)
- Envoi SMTP mocké en CI, idempotence stricte (`idempotency_key`), gestion `FAILED`
- Branchement réel `entretiens` -> `notifications` et `GET /api/notifications/me` cloisonné
"""

import html
import secrets
import smtplib
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from recrutement_api.core.config import Settings, get_settings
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
from recrutement_api.modules.documents.models import Document, DocumentMime, DocumentType
from recrutement_api.modules.documents.storage import (
    compute_sha256,
    generate_storage_key,
    write_document_bytes,
)
from recrutement_api.modules.entretiens.models import (
    Entretien,
    EvaluationAssignment,
    EvaluationAssignmentStatus,
    StatutEntretien,
)
from recrutement_api.modules.entretiens.ports import get_notification_port
from recrutement_api.modules.entretiens.router import get_optional_current_user
from recrutement_api.modules.evaluations.models import (
    Evaluation,
    EvaluationNote,
    StatutEvaluation,
)
from recrutement_api.modules.notifications import (
    EmailSlotOption,
    NotificationEventType,
    NotificationStatus,
    SmtpEmailTransport,
    SmtpInterviewNotificationPort,
    render_changement_etape_decision,
    render_changement_plage,
    render_confirmation_creneau,
    render_convocation_entretien,
    render_desistement_urgence,
    send_changement_etape_decision_email,
    send_email_notification,
)
from recrutement_api.modules.notifications.models import Notification
from recrutement_api.modules.offres.models import Offre, OffreStatus, OffreVersion
from recrutement_api.modules.organisation.models import Competence, Department, UserCompetence

MINIMAL_PDF_BYTES = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


@dataclass
class _CapturedEmail:
    recipient_email: str
    subject: str
    body_text: str
    body_html: str


@dataclass
class _MockEmailTransport:
    sent: list[_CapturedEmail] = field(default_factory=list)
    fail_next: bool = False
    fail_with: Exception | None = None

    def send_email(
        self,
        *,
        recipient_email: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> None:
        if self.fail_next:
            self.fail_next = False
            raise self.fail_with or smtplib.SMTPConnectError(421, b"SMTP temporairement indispo")
        self.sent.append(
            _CapturedEmail(
                recipient_email=recipient_email,
                subject=subject,
                body_text=body_text,
                body_html=body_html,
            )
        )


@dataclass
class _Be09Seed:
    drh: AuthenticatedUser
    recruteur: AuthenticatedUser
    manager: AuthenticatedUser
    eval_interne: AuthenticatedUser
    mehdi: AuthenticatedUser
    adel: AuthenticatedUser
    sarah_user: AuthenticatedUser
    youssef_user: AuthenticatedUser
    offre_id: int
    offre_version_v1_id: int
    fiche_version_v1_id: int
    demande_id: int
    crit_powerbi_id: int
    crit_sql_id: int
    sarah_candidat_id: int
    sarah_candidature_id: int
    second_candidature_id: int
    sarah_cv_doc_id: int
    mailer: _MockEmailTransport
    storage_dir: Path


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
def be09_env(app: FastAPI, tmp_path: Path) -> Iterator[tuple[TestClient, _Be09Seed]]:
    engine = get_engine()
    suffix = secrets.token_hex(6)
    mailer = _MockEmailTransport()
    storage_dir = tmp_path / "docs_storage"
    storage_dir.mkdir(parents=True, exist_ok=True)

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
        sarah_u = _make_user("sarah", UserRole.CANDIDAT, None)
        youssef_u = _make_user("youssef", UserRole.CANDIDAT, None)

        comp_pbi = Competence(libelle=f"Power BI {suffix}", categorie="data")
        comp_sql = Competence(libelle=f"SQL Bancaire {suffix}", categorie="data")
        session.add(comp_pbi)
        session.add(comp_sql)
        session.flush()
        assert comp_pbi.id is not None
        assert comp_sql.id is not None
        created_comp_ids.extend([comp_pbi.id, comp_sql.id])

        assert mehdi_u.id is not None
        assert adel_u.id is not None
        for uid in (mehdi_u.id, adel_u.id):
            session.add(UserCompetence(user_id=uid, competence_id=comp_pbi.id, niveau=5))
            session.add(UserCompetence(user_id=uid, competence_id=comp_sql.id, niveau=4))

        assert manager_u.id is not None
        assert recruteur_u.id is not None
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

        fv1 = FicheVersion(
            demande_id=demande.id,
            numero=1,
            cause=DemandeCause.CREATION_POSTE.value,
            justification="Renforcement équipe Data Bancaire",
            intitule="Analyste de Données",
            missions="Concevoir et fiabiliser les tableaux de bord bancaires.",
            responsabilites="Qualité des données et restitution métier.",
            nb_postes=2,
            lieux_json=[{"ville": "Alger", "nb_postes": 2}],
            experience_min_mois=24,
            langues_json=[{"langue": "FR", "niveau": "courant"}],
            author_id=manager_u.id,
        )
        session.add(fv1)
        session.flush()
        assert fv1.id is not None

        crit_pbi = DemandeCritere(
            fiche_version_id=fv1.id,
            libelle="Maîtrise Power BI en production",
            competence_id=comp_pbi.id,
            categorie=CritereCategorie.INDISPENSABLE.value,
            rang=1,
            poids=Decimal("60.00"),
            mode_verification=ModeVerification.ENTRETIEN.value,
        )
        crit_sql = DemandeCritere(
            fiche_version_id=fv1.id,
            libelle="Requêtes SQL analytiques bancaires",
            competence_id=comp_sql.id,
            categorie=CritereCategorie.FORMABLE.value,
            rang=2,
            poids=Decimal("40.00"),
            mode_verification=ModeVerification.TEST.value,
        )
        session.add(crit_pbi)
        session.add(crit_sql)
        session.flush()
        assert crit_pbi.id is not None
        assert crit_sql.id is not None

        fv1.locked_at = datetime.now(UTC)
        session.add(fv1)
        session.flush()

        offre = Offre(
            demande_id=demande.id,
            recruteur_id=recruteur_u.id,
            fiche_version_id=fv1.id,
            statut=OffreStatus.EN_EVALUATION.value,
            version_courante=1,
        )
        session.add(offre)
        session.flush()
        assert offre.id is not None
        created_offre_ids.append(offre.id)

        ov1 = OffreVersion(
            offre_id=offre.id,
            numero=1,
            fiche_version_id=fv1.id,
            intitule="Analyste de Données (Banque)",
            missions="Tableaux de bord Power BI et SQL bancaire.",
            lieu="Alger",
            qualifications="Expérience Power BI en production.",
            conditions="CDI",
            author_id=recruteur_u.id,
        )
        session.add(ov1)
        session.flush()
        assert ov1.id is not None

        assert sarah_u.id is not None
        assert youssef_u.id is not None
        sarah_cand = Candidat(
            user_id=sarah_u.id,
            email=sarah_u.email,
            nom="Benali",
            prenom="Sarah",
        )
        second_cand = Candidat(
            user_id=youssef_u.id,
            email=youssef_u.email,
            nom="Khelifi",
            prenom="Youssef",
        )
        session.add(sarah_cand)
        session.add(second_cand)
        session.flush()
        assert sarah_cand.id is not None
        assert second_cand.id is not None
        created_candidat_ids.extend([sarah_cand.id, second_cand.id])

        sarah_c = Candidature(
            candidat_id=sarah_cand.id,
            offre_id=offre.id,
            canal_source=CanalSource.PLATEFORME.value,
            statut=StatutCandidature.PRESELECTIONNEE.value,
        )
        second_c = Candidature(
            candidat_id=second_cand.id,
            offre_id=offre.id,
            canal_source=CanalSource.RESEAU_PRO.value,
            statut=StatutCandidature.PRESELECTIONNEE.value,
        )
        session.add(sarah_c)
        session.add(second_c)
        session.flush()
        assert sarah_c.id is not None
        assert second_c.id is not None
        created_candidature_ids.extend([sarah_c.id, second_c.id])

        # Dépose un vrai PDF sur disque pour vérifier la révocation CV ABAC en bout-en-bout.
        storage_key = generate_storage_key(DocumentMime.PDF)
        write_document_bytes(storage_dir, storage_key, MINIMAL_PDF_BYTES)
        cv_doc = Document(
            candidature_id=sarah_c.id,
            type=DocumentType.CV.value,
            nom_fichier="cv_sarah_benali.pdf",
            chemin_stockage=storage_key,
            mime=DocumentMime.PDF.value,
            taille_octets=len(MINIMAL_PDF_BYTES),
            sha256=compute_sha256(MINIMAL_PDF_BYTES),
        )
        session.add(cv_doc)
        session.flush()
        assert cv_doc.id is not None

        session.commit()

        seed = _Be09Seed(
            drh=_to_auth_user(drh_u),
            recruteur=_to_auth_user(recruteur_u),
            manager=_to_auth_user(manager_u),
            eval_interne=_to_auth_user(eval_int_u),
            mehdi=_to_auth_user(mehdi_u),
            adel=_to_auth_user(adel_u),
            sarah_user=_to_auth_user(sarah_u),
            youssef_user=_to_auth_user(youssef_u),
            offre_id=offre.id,
            offre_version_v1_id=ov1.id,
            fiche_version_v1_id=fv1.id,
            demande_id=demande.id,
            crit_powerbi_id=crit_pbi.id,
            crit_sql_id=crit_sql.id,
            sarah_candidat_id=sarah_cand.id,
            sarah_candidature_id=sarah_c.id,
            second_candidature_id=second_c.id,
            sarah_cv_doc_id=cv_doc.id,
            mailer=mailer,
            storage_dir=storage_dir,
        )

    test_settings = Settings(
        database_url=get_settings().database_url,
        document_storage_dir=str(storage_dir),
    )
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_notification_port] = lambda: SmtpInterviewNotificationPort(
        transport=mailer
    )
    try:
        with TestClient(app) as client:
            yield client, seed
    finally:
        app.dependency_overrides.clear()
        with Session(engine) as session:
            # Nettoyage ordonné des données de test (audit_logs append-only : on nettoie le reste).
            if created_user_ids:
                session.exec(
                    text("DELETE FROM notifications WHERE user_id = ANY(:ids)").bindparams(
                        ids=created_user_ids
                    )
                )
            if created_candidat_ids:
                session.exec(
                    text("DELETE FROM notifications WHERE candidat_id = ANY(:ids)").bindparams(
                        ids=created_candidat_ids
                    )
                )
            if created_candidature_ids:
                session.exec(
                    text("DELETE FROM entretiens WHERE candidature_id = ANY(:ids)").bindparams(
                        ids=created_candidature_ids
                    )
                )
                session.exec(
                    text("DELETE FROM documents WHERE candidature_id = ANY(:ids)").bindparams(
                        ids=created_candidature_ids
                    )
                )
                session.exec(
                    text("DELETE FROM candidatures WHERE id = ANY(:ids)").bindparams(
                        ids=created_candidature_ids
                    )
                )
            if created_candidat_ids:
                session.exec(
                    text("DELETE FROM candidats WHERE id = ANY(:ids)").bindparams(
                        ids=created_candidat_ids
                    )
                )
            if created_offre_ids:
                session.exec(
                    text("ALTER TABLE offre_versions DISABLE TRIGGER trg_offre_versions_immutable")
                )
                session.exec(
                    text("DELETE FROM offres WHERE id = ANY(:ids)").bindparams(
                        ids=created_offre_ids
                    )
                )
                session.exec(
                    text("ALTER TABLE offre_versions ENABLE TRIGGER trg_offre_versions_immutable")
                )
            if created_demande_ids:
                session.exec(
                    text("ALTER TABLE fiche_versions DISABLE TRIGGER trg_fiche_versions_immutable")
                )
                session.exec(
                    text(
                        "ALTER TABLE demande_criteria DISABLE TRIGGER "
                        "trg_demande_criteria_immutable"
                    )
                )
                session.exec(
                    text("DELETE FROM demandes WHERE id = ANY(:ids)").bindparams(
                        ids=created_demande_ids
                    )
                )
                session.exec(
                    text(
                        "ALTER TABLE demande_criteria ENABLE TRIGGER trg_demande_criteria_immutable"
                    )
                )
                session.exec(
                    text("ALTER TABLE fiche_versions ENABLE TRIGGER trg_fiche_versions_immutable")
                )
            if created_user_ids:
                session.exec(
                    text("DELETE FROM availability_slots WHERE user_id = ANY(:ids)").bindparams(
                        ids=created_user_ids
                    )
                )
                session.exec(
                    text("DELETE FROM user_competences WHERE user_id = ANY(:ids)").bindparams(
                        ids=created_user_ids
                    )
                )
                session.exec(
                    text("DELETE FROM users WHERE id = ANY(:ids)").bindparams(ids=created_user_ids)
                )
            if created_comp_ids:
                session.exec(
                    text("DELETE FROM competences WHERE id = ANY(:ids)").bindparams(
                        ids=created_comp_ids
                    )
                )
            if created_dept_ids:
                session.exec(
                    text("DELETE FROM departments WHERE id = ANY(:ids)").bindparams(
                        ids=created_dept_ids
                    )
                )
            session.commit()


def _create_interview_for_mehdi(
    app: FastAPI,
    client: TestClient,
    seed: _Be09Seed,
    *,
    candidature_id: int | None = None,
    evaluator_id: int | None = None,
    critere_ids: list[int] | None = None,
    hours_offset: int = 24,
) -> dict[str, object]:
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(
        hours=hours_offset
    )
    end = start + timedelta(hours=1)
    alt_start = start + timedelta(hours=2)
    alt_end = alt_start + timedelta(hours=1)

    _as_user(app, seed.eval_interne)
    resp = client.post(
        "/api/entretiens",
        json={
            "candidature_id": candidature_id or seed.sarah_candidature_id,
            "type": "technique",
            "duree_minutes": 60,
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.local/entretien-data",
            "debut": start.isoformat(),
            "fin": end.isoformat(),
            "consignes_candidat": "Préparez un exemple concret de tableau de bord Power BI.",
            "proposed_slots": [
                {"debut": start.isoformat(), "fin": end.isoformat()},
                {"debut": alt_start.isoformat(), "fin": alt_end.isoformat()},
            ],
            "assignments": [
                {
                    "evaluator_id": evaluator_id or seed.mehdi.id,
                    "critere_ids": (
                        critere_ids
                        if critere_ids is not None
                        else [seed.crit_powerbi_id, seed.crit_sql_id]
                    ),
                }
            ],
        },
    )
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


# ===========================================================================
# 1. MODULE ÉVALUATIONS (Grilles versionnées & révocation CV immédiate)
# ===========================================================================


def test_rg_23_brouillon_copilote_a9_observations_sans_notes_et_prive(
    app: FastAPI,
    be09_env: tuple[TestClient, _Be09Seed],
) -> None:
    client, seed = be09_env
    interview = _create_interview_for_mehdi(app, client, seed)
    entretien_id = int(str(interview["id"]))

    # A9 Copilote sauvegarde un brouillon structuré SANS proposer de note (note=None).
    _as_user(app, seed.mehdi)
    resp = client.put(
        f"/api/entretiens/{entretien_id}/evaluation",
        json={
            "via_ia": True,
            "notes": [
                {
                    "critere_id": seed.crit_powerbi_id,
                    "note": None,
                    "observation": "Modélisation en étoile et DAX avancés sur projet bancaire.",
                }
            ],
            "appreciation_generale": "Premier jet d'observations.",
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["statut"] == "BROUILLON"
    assert data["grille_version_id"] == seed.fiche_version_v1_id
    assert data["grille_version_numero"] == 1
    assert data["cv_access_revoked"] is False
    assert len(data["notes"]) == 1
    assert data["notes"][0]["note"] is None

    # L'affectation passe en EN_COURS et Mehdi conserve l'accès CV tant que non soumise.
    dl_resp = client.get(f"/api/documents/{seed.sarah_cv_doc_id}/download")
    assert dl_resp.status_code == 200

    with Session(get_engine()) as session:
        assign = session.exec(
            select(EvaluationAssignment).where(
                EvaluationAssignment.entretien_id == entretien_id,
                EvaluationAssignment.evaluator_id == seed.mehdi.id,
            )
        ).first()
        assert assign is not None
        assert assign.status == EvaluationAssignmentStatus.EN_COURS.value

        audit_row = session.exec(
            select(AuditLog).where(
                AuditLog.entity_type == "evaluation",
                AuditLog.action == "evaluation.brouillon_enregistre",
                AuditLog.entity_id == data["id"],
            )
        ).first()
        assert audit_row is not None
        assert audit_row.via_ia is True
        assert audit_row.fiche_version_id == seed.fiche_version_v1_id

    # Le brouillon reste strictement privé : DRH / Recruteur ne le voient pas avant soumission.
    _as_user(app, seed.drh)
    drh_list = client.get(f"/api/entretiens/{entretien_id}/evaluations")
    assert drh_list.status_code == 200
    assert drh_list.json()["total"] == 0

    # Mehdi peut relire son propre brouillon.
    _as_user(app, seed.mehdi)
    my_eval = client.get(f"/api/entretiens/{entretien_id}/evaluation")
    assert my_eval.status_code == 200
    assert my_eval.json()["id"] == data["id"]


def test_rg_23_soumission_incomplete_refusee_422_et_acces_cv_conserve(
    app: FastAPI,
    be09_env: tuple[TestClient, _Be09Seed],
) -> None:
    client, seed = be09_env
    interview = _create_interview_for_mehdi(app, client, seed)
    entretien_id = int(str(interview["id"]))

    _as_user(app, seed.mehdi)

    # 1. Soumission sans aucun brouillon ni payload -> 422.
    r1 = client.post(f"/api/entretiens/{entretien_id}/evaluation/soumettre")
    assert r1.status_code == 422
    assert r1.json()["detail"]["code"] == "EVALUATION_INCOMPLETE"
    assert set(r1.json()["detail"]["details"]["missing_critere_ids"]) == {
        seed.crit_powerbi_id,
        seed.crit_sql_id,
    }

    # 2. Critère manquant (1 seul sur 2) -> 422.
    r2 = client.post(
        f"/api/entretiens/{entretien_id}/evaluation/soumettre",
        json={
            "notes": [
                {
                    "critere_id": seed.crit_powerbi_id,
                    "note": 5,
                    "observation": "Solide expérience DAX en banque.",
                }
            ],
            "appreciation_generale": "Très bon profil.",
            "recommandation": "favorable",
        },
    )
    assert r2.status_code == 422
    assert r2.json()["detail"]["details"]["missing_critere_ids"] == [seed.crit_sql_id]

    # 3. Observation vide sur un critère -> 422.
    r3 = client.post(
        f"/api/entretiens/{entretien_id}/evaluation/soumettre",
        json={
            "notes": [
                {
                    "critere_id": seed.crit_powerbi_id,
                    "note": 4,
                    "observation": "Très bien.",
                },
                {
                    "critere_id": seed.crit_sql_id,
                    "note": 4,
                    "observation": "   ",
                },
            ],
            "appreciation_generale": "Bon profil.",
            "recommandation": "favorable",
        },
    )
    assert r3.status_code == 422
    assert r3.json()["detail"]["details"]["missing_observation_critere_ids"] == [seed.crit_sql_id]

    # 4. Note hors plage 1..5 -> 422 (validation Pydantic).
    r4 = client.post(
        f"/api/entretiens/{entretien_id}/evaluation/soumettre",
        json={
            "notes": [
                {"critere_id": seed.crit_powerbi_id, "note": 6, "observation": "Hors borne"},
                {"critere_id": seed.crit_sql_id, "note": 4, "observation": "OK"},
            ],
            "appreciation_generale": "Bon.",
            "recommandation": "favorable",
        },
    )
    assert r4.status_code == 422

    # 5. Recommandation manquante -> 422.
    r5 = client.post(
        f"/api/entretiens/{entretien_id}/evaluation/soumettre",
        json={
            "notes": [
                {"critere_id": seed.crit_powerbi_id, "note": 4, "observation": "Solide."},
                {"critere_id": seed.crit_sql_id, "note": 3, "observation": "Correct."},
            ],
            "appreciation_generale": "Profil intéressant.",
        },
    )
    assert r5.status_code == 422
    assert "recommandation" in r5.json()["detail"]["details"]["missing_fields"]

    # 6. Critère non assigné -> 422.
    r6 = client.put(
        f"/api/entretiens/{entretien_id}/evaluation",
        json={
            "notes": [{"critere_id": 999999999, "note": 4, "observation": "Hors périmètre"}],
        },
    )
    assert r6.status_code == 422
    assert r6.json()["detail"]["code"] == "UNASSIGNED_CRITERION"

    # Aucune révocation n'a eu lieu : Mehdi peut toujours consulter le CV.
    dl_resp = client.get(f"/api/documents/{seed.sarah_cv_doc_id}/download")
    assert dl_resp.status_code == 200


def test_rg_23_soumission_complete_fige_grille_version_revoque_cv_immediatement_et_audit(
    app: FastAPI,
    be09_env: tuple[TestClient, _Be09Seed],
) -> None:
    client, seed = be09_env
    interview = _create_interview_for_mehdi(app, client, seed)
    entretien_id = int(str(interview["id"]))

    # Avant soumission : Mehdi a bien accès au CV de Sarah (API + RAG ABAC).
    _as_user(app, seed.mehdi)
    before_dl = client.get(f"/api/documents/{seed.sarah_cv_doc_id}/download")
    assert before_dl.status_code == 200
    assert before_dl.content == MINIMAL_PDF_BYTES

    with Session(get_engine()) as session:
        assert seed.sarah_candidature_id in get_accessible_candidature_ids(session, seed.mehdi)

    # Sauvegarde complète en brouillon puis soumission sans re-passer le body.
    draft_resp = client.put(
        f"/api/entretiens/{entretien_id}/evaluation",
        json={
            "notes": [
                {
                    "critere_id": seed.crit_powerbi_id,
                    "note": 5,
                    "observation": "A déployé 4 tableaux de bord bancaires Power BI en production.",
                },
                {
                    "critere_id": seed.crit_sql_id,
                    "note": 4,
                    "observation": "Requêtes analytiques fenêtrées maîtrisées.",
                },
            ],
            "appreciation_generale": "Excellente maîtrise opérationnelle, prête dès J1.",
            "recommandation": "favorable",
        },
    )
    assert draft_resp.status_code == 200

    submit_resp = client.post(f"/api/entretiens/{entretien_id}/evaluation/soumettre")
    assert submit_resp.status_code == 200, submit_resp.text
    submitted = submit_resp.json()
    assert submitted["statut"] == "SOUMISE"
    assert submitted["soumise_le"] is not None
    assert submitted["grille_version_id"] == seed.fiche_version_v1_id
    assert submitted["recommandation"] == "favorable"
    assert submitted["cv_access_revoked"] is True

    # RÉVOCATION IMMÉDIATE CV (anti-faille Mehdi) : 403 sur téléchargement + 0 accès RAG !
    after_dl = client.get(f"/api/documents/{seed.sarah_cv_doc_id}/download")
    assert after_dl.status_code == 403

    with Session(get_engine()) as session:
        assert seed.sarah_candidature_id not in get_accessible_candidature_ids(session, seed.mehdi)

        assign = session.exec(
            select(EvaluationAssignment).where(
                EvaluationAssignment.entretien_id == entretien_id,
                EvaluationAssignment.evaluator_id == seed.mehdi.id,
            )
        ).first()
        assert assign is not None
        assert assign.status == EvaluationAssignmentStatus.SOUMISE.value

        ent_row = session.get(Entretien, entretien_id)
        assert ent_row is not None
        assert ent_row.statut == StatutEntretien.REALISE.value

        cand_row = session.get(Candidature, seed.sarah_candidature_id)
        assert cand_row is not None
        assert cand_row.statut == StatutCandidature.EVALUEE.value

        # Audit immuable : soumission + refus document.access_denied présents.
        eval_audit = session.exec(
            select(AuditLog).where(
                AuditLog.entity_type == "evaluation",
                AuditLog.entity_id == submitted["id"],
                AuditLog.action == "evaluation.soumise",
            )
        ).first()
        assert eval_audit is not None
        assert eval_audit.fiche_version_id == seed.fiche_version_v1_id
        assert eval_audit.metadata_json.get("cv_access_revoked") is True

        denied_audit = session.exec(
            select(AuditLog).where(
                AuditLog.action == "document.access_denied",
                AuditLog.actor_id == seed.mehdi.id,
                AuditLog.entity_id == seed.sarah_cv_doc_id,
            )
        ).first()
        assert denied_audit is not None

    # Grille verrouillée après soumission : toute ré-édition ou re-soumission renvoie 409.
    resubmit = client.post(f"/api/entretiens/{entretien_id}/evaluation/soumettre")
    assert resubmit.status_code == 409
    assert resubmit.json()["detail"]["code"] == "EVALUATION_ALREADY_SUBMITTED"

    reedit = client.put(
        f"/api/entretiens/{entretien_id}/evaluation",
        json={"notes": [], "appreciation_generale": "Tentative modification"},
    )
    assert reedit.status_code == 409


def test_rg_13_audit_samira_grille_version_figee_et_detection_divergence_v1_v2(
    app: FastAPI,
    be09_env: tuple[TestClient, _Be09Seed],
) -> None:
    client, seed = be09_env
    # Entretien 1 créé sur v1 -> évalué sur v1.
    ent1 = _create_interview_for_mehdi(
        app,
        client,
        seed,
        candidature_id=seed.sarah_candidature_id,
        hours_offset=24,
    )
    ent1_id = int(str(ent1["id"]))

    _as_user(app, seed.mehdi)
    r1 = client.post(
        f"/api/entretiens/{ent1_id}/evaluation/soumettre",
        json={
            "notes": [
                {"critere_id": seed.crit_powerbi_id, "note": 5, "observation": "Top sur v1."},
                {"critere_id": seed.crit_sql_id, "note": 4, "observation": "Solide sur v1."},
            ],
            "appreciation_generale": "Candidat 1 évalué sur v1.",
            "recommandation": "favorable",
        },
    )
    assert r1.status_code == 200
    assert r1.json()["grille_version_id"] == seed.fiche_version_v1_id

    # Évolution de la fiche & de l'offre en v2 en cours de campagne (cas Samira).
    with Session(get_engine()) as session:
        fv2 = FicheVersion(
            demande_id=seed.demande_id,
            numero=2,
            cause=DemandeCause.CREATION_POSTE.value,
            justification="Ajout critère gouvernance données",
            intitule="Analyste de Données Senior",
            missions="Missions v2.",
            responsabilites="Responsabilités v2.",
            nb_postes=2,
            lieux_json=[{"ville": "Alger", "nb_postes": 2}],
            experience_min_mois=36,
            langues_json=[{"langue": "FR", "niveau": "courant"}],
            author_id=seed.manager.id,
        )
        session.add(fv2)
        session.flush()
        assert fv2.id is not None

        crit_v2 = DemandeCritere(
            fiche_version_id=fv2.id,
            libelle="Architecture Power BI v2",
            competence_id=None,
            categorie=CritereCategorie.INDISPENSABLE.value,
            rang=1,
            poids=Decimal("100.00"),
            mode_verification=ModeVerification.ENTRETIEN.value,
        )
        session.add(crit_v2)
        session.flush()
        assert crit_v2.id is not None

        fv2.locked_at = datetime.now(UTC)
        session.add(fv2)

        ov2 = OffreVersion(
            offre_id=seed.offre_id,
            numero=2,
            fiche_version_id=fv2.id,
            intitule="Analyste de Données Senior (Banque)",
            missions="Missions v2.",
            lieu="Alger",
            qualifications="Expérience v2.",
            conditions="CDI",
            motif_modification="Ajustement profil suite aux premiers entretiens.",
            author_id=seed.recruteur.id,
        )
        session.add(ov2)
        offre = session.get(Offre, seed.offre_id)
        assert offre is not None
        offre.version_courante = 2
        offre.fiche_version_id = fv2.id
        session.add(offre)
        session.commit()
        fv2_id = fv2.id
        crit_v2_id = crit_v2.id

    # Entretien 2 créé après passage en v2 -> évalué sur v2.
    ent2 = _create_interview_for_mehdi(
        app,
        client,
        seed,
        candidature_id=seed.second_candidature_id,
        evaluator_id=seed.adel.id,
        critere_ids=[crit_v2_id],
        hours_offset=48,
    )
    ent2_id = int(str(ent2["id"]))

    _as_user(app, seed.adel)
    r2 = client.post(
        f"/api/entretiens/{ent2_id}/evaluation/soumettre",
        json={
            "notes": [
                {"critere_id": crit_v2_id, "note": 4, "observation": "Évalué sur la grille v2."}
            ],
            "appreciation_generale": "Candidat 2 évalué sur v2.",
            "recommandation": "reserve",
        },
    )
    assert r2.status_code == 200
    assert r2.json()["grille_version_id"] == fv2_id
    assert r2.json()["grille_version_numero"] == 2

    # Samira (DRH) consulte les évaluations de l'offre : divergence v1 vs v2 signalée !
    _as_user(app, seed.drh)
    drh_resp = client.get(f"/api/evaluations?offre_id={seed.offre_id}")
    assert drh_resp.status_code == 200
    listing = drh_resp.json()
    assert listing["total"] == 2
    assert listing["version_divergence_detected"] is True
    assert set(listing["distinct_grille_version_ids"]) == {seed.fiche_version_v1_id, fv2_id}


def test_evaluations_rbac_abac_cloisonnement_et_contraintes_db(
    app: FastAPI,
    be09_env: tuple[TestClient, _Be09Seed],
) -> None:
    client, seed = be09_env
    interview = _create_interview_for_mehdi(app, client, seed)
    entretien_id = int(str(interview["id"]))

    # Évaluateur non assigné (Adel) -> 403 sur PUT, POST soumettre et GET.
    _as_user(app, seed.adel)
    assert (
        client.put(f"/api/entretiens/{entretien_id}/evaluation", json={"notes": []}).status_code
        == 403
    )
    assert client.post(f"/api/entretiens/{entretien_id}/evaluation/soumettre").status_code == 403
    assert client.get(f"/api/entretiens/{entretien_id}/evaluation").status_code == 403
    assert client.get(f"/api/entretiens/{entretien_id}/evaluations").status_code == 403

    # Candidat (Sarah) -> 403 partout sur les grilles.
    _as_user(app, seed.sarah_user)
    assert (
        client.put(f"/api/entretiens/{entretien_id}/evaluation", json={"notes": []}).status_code
        == 403
    )
    assert client.get("/api/evaluations").status_code == 403

    # Entretien inexistant -> 404.
    _as_user(app, seed.mehdi)
    assert client.get("/api/entretiens/999999999/evaluation").status_code == 404

    # Campagne clôturée -> 403 (A9 : accès refusé campagne close).
    with Session(get_engine()) as session:
        offre = session.get(Offre, seed.offre_id)
        assert offre is not None
        offre.statut = OffreStatus.CLOTUREE_RETENUE.value
        session.add(offre)
        session.commit()

    closed_resp = client.put(f"/api/entretiens/{entretien_id}/evaluation", json={"notes": []})
    assert closed_resp.status_code == 403
    assert closed_resp.json()["detail"]["code"] == "CAMPAIGN_CLOSED"

    # Contrainte PostgreSQL CHECK (note 1..5) & UNIQUE(entretien_id, evaluator_id).
    with Session(get_engine()) as session:
        ev = Evaluation(
            entretien_id=entretien_id,
            evaluator_id=seed.mehdi.id,
            grille_version_id=seed.fiche_version_v1_id,
            statut=StatutEvaluation.BROUILLON.value,
        )
        session.add(ev)
        session.flush()
        assert ev.id is not None

        session.add(
            EvaluationNote(
                evaluation_id=ev.id,
                critere_id=seed.crit_powerbi_id,
                note=7,
                observation="Note invalide en DB",
            )
        )
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


# ===========================================================================
# 2. MODULE NOTIFICATIONS (5 templates CDC §3.3, SMTP, idempotence, /me)
# ===========================================================================


def test_cinq_templates_email_obligatoires_champs_cdc_et_securite_xss_crlf() -> None:
    t1 = datetime(2027, 1, 12, 14, 0, tzinfo=UTC)
    t2 = datetime(2027, 1, 12, 15, 0, tzinfo=UTC)
    t3 = datetime(2027, 1, 14, 10, 0, tzinfo=UTC)
    t4 = datetime(2027, 1, 14, 11, 0, tzinfo=UTC)
    slots = [
        EmailSlotOption(debut=t1, fin=t2, is_primary=True),
        EmailSlotOption(debut=t3, fin=t4, is_primary=False),
    ]

    # 1. Convocation entretien (avec tentative XSS + CRLF)
    conv = render_convocation_entretien(
        recipient_name="Sarah <script>alert(1)</script>",
        offre_titre="Marketing Digital\r\nBcc: evil@attacker.com",
        type_entretien="mise_en_situation",
        duree_minutes=60,
        modalite="visio",
        lieu_ou_lien="https://meet.doxa.local/sarah",
        debut=t1,
        fin=t2,
        consignes_preparation="Préparez un cas pratique d'acquisition digitale.",
        proposed_slots=slots,
        action_url="http://localhost:5173/candidat/entretiens/42?token=tok123",
    )
    assert "\r" not in conv.subject
    assert "\n" not in conv.subject
    assert "<script>" not in conv.body_html
    assert "&lt;script&gt;" in conv.body_html
    for body in (html.unescape(conv.body_html), conv.body_text):
        assert "Marketing Digital" in body
        assert "Mise en situation professionnelle" in body
        assert "MISE_EN_SITUATION" not in body
        assert "60 minutes" in body
        assert "https://meet.doxa.local/sarah" in body
        assert "Préparez un cas pratique d'acquisition digitale." in body
        assert "http://localhost:5173/candidat/entretiens/42?token=tok123" in body
        assert "Plage 1" in body
        assert "Plage 2" in body

    # 2. Confirmation de créneau (source de vérité unique)
    conf = render_confirmation_creneau(
        recipient_name="Sarah Benali",
        offre_titre="Marketing Digital",
        type_entretien="technique",
        duree_minutes=60,
        modalite="visio",
        lieu_ou_lien="https://meet.doxa.local/sarah",
        debut=t3,
        fin=t4,
    )
    for body in (conf.body_html, conf.body_text):
        assert "référence unique" in body.lower()
        assert "14 janvier 2027" in body
        assert "10h00" in body

    # 3. Changement de plage / Report traité (anti-quiproquo Sarah)
    chg = render_changement_plage(
        recipient_name="Sarah Benali",
        offre_titre="Marketing Digital",
        type_entretien="technique",
        duree_minutes=60,
        modalite="visio",
        lieu_ou_lien="https://meet.doxa.local/sarah",
        old_debut=t1,
        old_fin=t2,
        new_debut=t3,
        new_fin=t4,
    )
    for body in (chg.body_html, chg.body_text):
        assert "12 janvier 2027" in body
        assert "annulé" in body.lower()
        assert "14 janvier 2027" in body
        assert "10h00" in body

    # 4. Désistement évaluateur / Urgence (anti-déplacement inutile Mehdi)
    urg = render_desistement_urgence(
        recipient_name="Sarah Benali",
        offre_titre="Analyste de Données",
        type_entretien="technique",
        old_debut=t1,
        old_fin=t2,
        proposed_slots=[EmailSlotOption(debut=t3, fin=t4, is_primary=True)],
        action_url="http://localhost:5173/candidat/entretiens/42?token=newtok",
    )
    for body in (urg.body_html, urg.body_text):
        assert "ne pas vous déplacer" in body.lower()
        assert "12 janvier 2027" in body
        assert "14 janvier 2027" in body
        assert "REPORT_A_TRAITER" not in body

    # 5. Changement d'étape / Décision finale (multi-candidatures Sarah)
    step = render_changement_etape_decision(
        recipient_name="Sarah Benali",
        offre_titre="Chargée de Communication",
        nouveau_statut="RETENUE",
        portal_url="http://localhost:5173/candidat/candidatures",
    )
    assert "Chargée de Communication" in step.subject
    for body in (step.body_html, step.body_text):
        assert "Chargée de Communication" in body
        assert "Candidature retenue" in body
        assert "RETENUE" not in body


def test_notifications_idempotence_et_echec_smtp_journalise_failed(
    be09_env: tuple[TestClient, _Be09Seed],
) -> None:
    _, seed = be09_env
    key = f"test:idemp:{secrets.token_hex(8)}"
    rendered = render_changement_etape_decision(
        recipient_name="Sarah Benali",
        offre_titre="Marketing Digital",
        nouveau_statut="PRESELECTIONNEE",
    )

    with Session(get_engine()) as session:
        # 1. Premier envoi en échec SMTP -> journalisé `FAILED` sans lever d'exception.
        seed.mailer.fail_next = True
        failed_notif = send_email_notification(
            session,
            recipient_email=seed.sarah_user.email,
            event_type=NotificationEventType.CHANGEMENT_ETAPE_DECISION,
            rendered=rendered,
            idempotency_key=key,
            user_id=seed.sarah_user.id,
            candidat_id=seed.sarah_candidat_id,
            transport=seed.mailer,
        )
        assert failed_notif.status == NotificationStatus.FAILED
        assert failed_notif.sent_at is None
        assert len(seed.mailer.sent) == 0

        # 2. Nouvelle tentative avec la même clé -> succès SMTP, passe à `SENT`.
        sent_notif = send_email_notification(
            session,
            recipient_email=seed.sarah_user.email,
            event_type=NotificationEventType.CHANGEMENT_ETAPE_DECISION,
            rendered=rendered,
            idempotency_key=key,
            user_id=seed.sarah_user.id,
            candidat_id=seed.sarah_candidat_id,
            transport=seed.mailer,
        )
        assert sent_notif.id == failed_notif.id
        assert sent_notif.status == NotificationStatus.SENT
        assert sent_notif.sent_at is not None
        assert len(seed.mailer.sent) == 1

        # 3. Troisième appel avec la même clé -> strictement idempotent (aucun 2e envoi SMTP).
        dedup_notif = send_email_notification(
            session,
            recipient_email=seed.sarah_user.email,
            event_type=NotificationEventType.CHANGEMENT_ETAPE_DECISION,
            rendered=rendered,
            idempotency_key=key,
            user_id=seed.sarah_user.id,
            candidat_id=seed.sarah_candidat_id,
            transport=seed.mailer,
        )
        assert dedup_notif.id == sent_notif.id
        assert len(seed.mailer.sent) == 1


def test_flux_entretiens_vers_notifications_et_historique_me_cloisonne(
    app: FastAPI,
    be09_env: tuple[TestClient, _Be09Seed],
) -> None:
    client, seed = be09_env

    # 1. Convocation d'entretien -> emails envoyés à Sarah (avec lien token) + copie Mehdi.
    interview = _create_interview_for_mehdi(app, client, seed, hours_offset=36)
    entretien_id = int(str(interview["id"]))
    slots = interview["proposed_slots"]
    assert isinstance(slots, list)
    assert len(slots) == 2
    second_slot_id = int(slots[1]["id"])
    raw_token = str(interview["candidate_slot_token"])

    sarah_convocations = [
        m for m in seed.mailer.sent if m.recipient_email == seed.sarah_user.email.lower()
    ]
    assert len(sarah_convocations) == 1
    assert raw_token in sarah_convocations[0].body_text
    assert "Analyste de Données (Banque)" in sarah_convocations[0].body_text
    assert "Entretien technique" in sarah_convocations[0].body_text
    assert "60 minutes" in sarah_convocations[0].body_text

    # 2. Sarah choisit la 2e plage proposée (Option B) -> email Changement de plage anti-quiproquo.
    _as_user(app, seed.sarah_user)
    choice_resp = client.post(
        f"/api/entretiens/{entretien_id}/candidat-reponse",
        json={"action": "CHOISIR_PLAGE", "proposed_slot_id": second_slot_id},
    )
    assert choice_resp.status_code == 200, choice_resp.text

    # 3. Désistement d'urgence de Mehdi -> alerte immédiate à Sarah + coordinateur interne.
    chosen_debut = datetime.fromisoformat(str(slots[1]["debut"]))
    chosen_fin = datetime.fromisoformat(str(slots[1]["fin"]))
    _as_user(app, seed.mehdi)
    desist_resp = client.post(
        "/api/entretiens/desistement",
        json={
            "debut": (chosen_debut - timedelta(minutes=30)).isoformat(),
            "fin": (chosen_fin + timedelta(minutes=30)).isoformat(),
            "motif": "Urgence client imprévue mardi après-midi",
        },
    )
    assert desist_resp.status_code == 200, desist_resp.text
    assert desist_resp.json()["impacted_count"] == 1

    # 4. Changement d'étape sur une 2e offre (multi-candidatures Sarah).
    with Session(get_engine()) as session:
        send_changement_etape_decision_email(
            session,
            recipient_email=seed.sarah_user.email,
            recipient_name="Sarah Benali",
            offre_titre="Chargée de Communication",
            nouveau_statut="PRESELECTIONNEE",
            idempotency_key=f"cand:stage:{secrets.token_hex(6)}",
            user_id=seed.sarah_user.id,
            candidat_id=seed.sarah_candidat_id,
            transport=seed.mailer,
        )

    # 5. GET /api/notifications/me côté Sarah -> voit tout son historique paginé et filtrable.
    _as_user(app, seed.sarah_user)
    me_resp = client.get("/api/notifications/me")
    assert me_resp.status_code == 200, me_resp.text
    payload = me_resp.json()
    assert payload["total"] == 4
    event_types = {item["event_type"] for item in payload["items"]}
    assert event_types == {
        NotificationEventType.CONVOCATION_ENTRETIEN.value,
        NotificationEventType.CHANGEMENT_PLAGE.value,
        NotificationEventType.DESISTEMENT_URGENCE.value,
        NotificationEventType.CHANGEMENT_ETAPE_DECISION.value,
    }
    assert all(item["status"] == "SENT" for item in payload["items"])
    assert all(item["canal"] == "email" for item in payload["items"])

    # Filtre par event_type.
    filtered = client.get("/api/notifications/me?event_type=entretien.desistement_urgence")
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert "ne pas vous déplacer" in filtered.json()["items"][0]["body_text"].lower()

    sarah_notif_id = payload["items"][0]["id"]
    detail_ok = client.get(f"/api/notifications/me/{sarah_notif_id}")
    assert detail_ok.status_code == 200

    # 6. Cloisonnement strict : Youssef ne voit AUCUN email de Sarah et reçoit 403 sur son ID.
    _as_user(app, seed.youssef_user)
    youssef_list = client.get("/api/notifications/me")
    assert youssef_list.status_code == 200
    assert youssef_list.json()["total"] == 0

    youssef_detail = client.get(f"/api/notifications/me/{sarah_notif_id}")
    assert youssef_detail.status_code == 403

    # 7. Non authentifié -> 401.
    _as_user(app, None)
    assert client.get("/api/notifications/me").status_code == 401


def test_smtp_email_transport_construit_message_multipart_valide() -> None:
    cfg = Settings(
        database_url=get_settings().database_url,
        smtp_host="127.0.0.1",
        smtp_port=1025,
        smtp_from_email="recrutement@doxa.local",
        smtp_from_name="Doxa Recrutement",
    )
    transport = SmtpEmailTransport(settings=cfg)
    msg = transport.build_message(
        recipient_email="sarah@example.com\r\nBcc: hack@evil.test",
        subject="Convocation\r\nX-Injected: 1",
        body_text="Bonjour Sarah, voici votre convocation.",
        body_html="<p>Bonjour Sarah, voici votre convocation.</p>",
    )
    assert "\r" not in msg["Subject"]
    assert "\n" not in msg["Subject"]
    assert "\r" not in msg["To"]
    assert "\n" not in msg["To"]
    assert msg.is_multipart()
    parts = list(msg.iter_parts())
    assert len(parts) == 2
    assert parts[0].get_content_type() == "text/plain"
    assert parts[1].get_content_type() == "text/html"


def test_notification_table_exists_and_enforces_email_canal_check(
    be09_env: tuple[TestClient, _Be09Seed],
) -> None:
    _, seed = be09_env
    with Session(get_engine()) as session:
        session.add(
            Notification(
                user_id=seed.sarah_user.id,
                recipient_email=seed.sarah_user.email,
                canal="sms",
                event_type=NotificationEventType.CHANGEMENT_ETAPE_DECISION.value,
                subject="SMS interdit",
                body_html="<p>x</p>",
                body_text="x",
                status=NotificationStatus.SENT.value,
                idempotency_key=f"bad-canal-{secrets.token_hex(6)}",
                sent_at=datetime.now(UTC),
            )
        )
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()
