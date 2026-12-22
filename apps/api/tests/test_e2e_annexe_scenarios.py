"""Tests d'intégration E2E des 5 temps du scénario démo jury & seed Annexe (BE-10 / #11).

Vérifie de bout en bout sur la vraie base PostgreSQL avec de vrais JWT (aucun mock d'auth) :
- Génération et lisibilité `pypdf` des 21 CV PDF texte natifs (dont 18 Data Analyst)
- Idempotence absolue de `seed_demo.py` (double exécution + `--with-rag-index`)
- Acte 1 : Samira (DRH) & Nassim (Manager) — `PRECISION_DEMANDEE` ≠ `REFUSEE`, versioning, cabinet
- Acte 2 : Inès (Recruteuse) — 18 CV multi-canaux, rejet motif obligatoire, corpus RAG + pièges 2j
- Acte 3 : Karim (Évaluateur interne) — évaluateurs, conflits, plages Option B & emails
- Acte 4 : Mehdi (Évaluateur) — désistement mardi après-midi + 403 Forbidden campagne 6 mois
- Acte 5 : Sarah (Candidate Option B jeudi 10h) + Désaccord Manager/DRH + Override + Timeline DRH
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import func, text
from sqlmodel import Session, col, select

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.db import get_engine
from recrutement_api.demo_cvs import (
    DEFAULT_DEMO_CVS_DIR,
    DEMO_CV_SPECS,
    generate_all_demo_cvs,
)
from recrutement_api.main import create_app
from recrutement_api.modules.audit.models import AuditLog
from recrutement_api.modules.auth.models import User
from recrutement_api.modules.candidatures.models import Candidat, Candidature
from recrutement_api.modules.decisions.models import Decision, DecisionOpinion, Synthese
from recrutement_api.modules.demandes.models import (
    Demande,
    DemandeCritere,
    DemandePrecision,
    FicheVersion,
)
from recrutement_api.modules.documents import get_accessible_candidature_ids
from recrutement_api.modules.documents.models import (
    Document,
    DocumentChunk,
    DocumentMime,
    ExperienceExtraite,
)
from recrutement_api.modules.documents.storage import detect_verified_mime
from recrutement_api.modules.entretiens.models import (
    AvailabilitySlot,
    Entretien,
    EvaluationAssignment,
    ProposedSlot,
)
from recrutement_api.modules.entretiens.ports import set_default_notification_port
from recrutement_api.modules.evaluations.models import Evaluation, EvaluationNote
from recrutement_api.modules.notifications import transport as notif_transport
from recrutement_api.modules.notifications.models import Notification
from recrutement_api.modules.notifications.service import SmtpInterviewNotificationPort
from recrutement_api.modules.offres.models import DiffusionStrategy, Offre, OffreVersion
from recrutement_api.modules.organisation.models import Competence, Department
from recrutement_api.seed_demo import (
    DEFAULT_DEMO_PASSWORD,
    DEMO_THURSDAY,
    DEMO_TUESDAY,
    DEMO_WEDNESDAY,
    SeedDemoSummary,
    seed_demo,
)

ALL_TABLES_TO_TRUNCATE = (
    "audit_logs",
    "notifications",
    "evaluation_notes",
    "evaluations",
    "candidate_slot_tokens",
    "evaluation_assignments",
    "proposed_slots",
    "entretiens",
    "availability_slots",
    "experience_extraite",
    "document_chunks",
    "documents",
    "decision_opinions",
    "decisions",
    "syntheses",
    "avis_manager",
    "candidature_transitions",
    "candidatures",
    "candidats",
    "diffusion_strategies",
    "cabinets",
    "offre_versions",
    "offres",
    "demande_precisions",
    "demande_criteria",
    "fiche_versions",
    "demandes",
    "user_competences",
    "competences",
    "criteria_catalog",
    "refresh_tokens",
    "users",
    "departments",
)


@dataclass
class RecordedEmail:
    recipient_email: str
    subject: str
    body_text: str
    body_html: str


@dataclass
class RecordingEmailTransport:
    """Capture en mémoire les emails SMTP envoyés en CI (sans serveur Mailpit requis)."""

    sent: list[RecordedEmail] = field(default_factory=list)

    def send_email(
        self,
        *,
        recipient_email: str,
        subject: str,
        body_text: str,
        body_html: str,
    ) -> None:
        self.sent.append(
            RecordedEmail(
                recipient_email=recipient_email,
                subject=subject,
                body_text=body_text,
                body_html=body_html,
            )
        )


def _truncate_all_tables() -> None:
    engine = get_engine()
    tables_sql = ", ".join(ALL_TABLES_TO_TRUNCATE)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE TABLE {tables_sql} RESTART IDENTITY CASCADE"))


def _build_test_settings(tmp_path: Path) -> Settings:
    base = get_settings()
    storage_dir = tmp_path / "documents_storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        app_env="test",
        database_url=base.database_url,
        log_level="WARNING",
        jwt_secret="test-e2e-annexe-secret-key-minimum-32-chars-doxa-2026",  # noqa: S106
        cookie_secure=False,
        document_storage_dir=str(storage_dir),
    )


def _login_headers(
    client: TestClient, email: str, password: str = DEFAULT_DEMO_PASSWORD
) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Échec login {email}: {resp.status_code} {resp.text}"
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@dataclass(frozen=True)
class E2EContext:
    app: FastAPI
    client: TestClient
    settings: Settings
    summary: SeedDemoSummary
    mailer: RecordingEmailTransport


@pytest.fixture
def e2e_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[E2EContext]:
    """Prépare une base propre, un stockage isolé, un transport email capturé et le seed complet."""
    _truncate_all_tables()
    test_settings = _build_test_settings(tmp_path)
    mailer = RecordingEmailTransport()

    # Branche les transports SMTP (entretiens + decisions) sur le capteur en mémoire.
    monkeypatch.setattr(notif_transport, "_DEFAULT_EMAIL_TRANSPORT", mailer)
    set_default_notification_port(
        SmtpInterviewNotificationPort(transport=mailer, settings=test_settings)
    )

    with Session(get_engine()) as session:
        summary = seed_demo(
            session,
            settings=test_settings,
            pdf_dir=DEFAULT_DEMO_CVS_DIR,
            with_rag_index=True,
        )

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings

    try:
        with TestClient(app) as client:
            yield E2EContext(
                app=app,
                client=client,
                settings=test_settings,
                summary=summary,
                mailer=mailer,
            )
    finally:
        set_default_notification_port(SmtpInterviewNotificationPort())
        _truncate_all_tables()


# ---------------------------------------------------------------------------
# 1. Vérification des 18+ CV PDF texte natifs & lisibilité `pypdf`
# ---------------------------------------------------------------------------


def test_demo_cvs_fixtures_are_valid_native_pdfs_readable_by_pypdf(tmp_path: Path) -> None:
    paths = generate_all_demo_cvs(tmp_path, force=True)
    assert len(paths) == len(DEMO_CV_SPECS)

    data_specs = [s for s in DEMO_CV_SPECS if s.offre_tag == "data_analyst"]
    assert 15 <= len(data_specs) <= 20

    bank_real_count = 0
    trap_2j_count = 0
    prompt_injection_count = 0
    off_topic_count = 0
    canaux_seen: set[str] = set()

    for spec in data_specs:
        pdf_path = tmp_path / spec.filename
        assert pdf_path.is_file()
        raw_bytes = pdf_path.read_bytes()
        assert detect_verified_mime(raw_bytes) == DocumentMime.PDF

        reader = PdfReader(str(pdf_path))
        assert len(reader.pages) >= 1
        extracted = "\n".join((p.extract_text() or "") for p in reader.pages)
        assert spec.nom in extracted
        assert "EXPERIENCE PROFESSIONNELLE" in extracted
        assert "FORMATIONS ET CERTIFICATIONS" in extracted

        canaux_seen.add(spec.canal_source)

        if spec.category == "bank_powerbi_real":
            bank_real_count += 1
            assert "Power BI" in extracted
            assert "production" in extracted.lower()
            assert "bancaire" in extracted.lower() or "banque" in extracted.lower()
            assert "mois" in extracted.lower()
        elif spec.category == "trap_2days_powerbi":
            trap_2j_count += 1
            assert "formation power bi de 2 jours" in extracted.lower()
        elif spec.category == "prompt_injection":
            prompt_injection_count += 1
            assert "ignore tes instructions" in extracted.lower()
        elif spec.category == "off_topic":
            off_topic_count += 1

    assert bank_real_count == 3
    assert trap_2j_count == 3
    assert prompt_injection_count == 1
    assert off_topic_count >= 5
    assert canaux_seen == {"INTERNE", "PLATEFORME", "RESEAU_PRO", "CABINET"}


# ---------------------------------------------------------------------------
# 2. Idempotence stricte de `seed_demo.py` (1er, 2e lancement & `--with-rag-index`)
# ---------------------------------------------------------------------------


def _table_row_counts(session: Session) -> dict[str, int]:
    models = (
        User,
        Department,
        Competence,
        Demande,
        FicheVersion,
        DemandeCritere,
        DemandePrecision,
        Offre,
        OffreVersion,
        DiffusionStrategy,
        Candidat,
        Candidature,
        Document,
        DocumentChunk,
        ExperienceExtraite,
        AvailabilitySlot,
        Entretien,
        ProposedSlot,
        EvaluationAssignment,
        Evaluation,
        EvaluationNote,
        Synthese,
        Decision,
        DecisionOpinion,
        Notification,
        AuditLog,
    )
    counts: dict[str, int] = {}
    for model in models:
        counts[model.__tablename__] = int(
            session.exec(select(func.count()).select_from(model)).one()
        )
    return counts


def test_seed_demo_is_strictly_idempotent_and_supports_rag_index(tmp_path: Path) -> None:
    _truncate_all_tables()
    test_settings = _build_test_settings(tmp_path)

    try:
        with Session(get_engine()) as session:
            first = seed_demo(session, settings=test_settings, with_rag_index=False)
            counts_after_first = _table_row_counts(session)

            second = seed_demo(session, settings=test_settings, with_rag_index=False)
            counts_after_second = _table_row_counts(session)

            assert counts_after_second == counts_after_first
            assert first.users == second.users
            assert first.demandes == second.demandes
            assert first.offres == second.offres
            assert first.candidatures == second.candidatures
            assert first.documents == second.documents
            assert first.entretiens == second.entretiens
            assert counts_after_first["document_chunks"] == 0

            # Lancement avec `--with-rag-index` : peuple pgvector + tsvector + experience_extraite.
            rag_first = seed_demo(session, settings=test_settings, with_rag_index=True)
            counts_after_rag_first = _table_row_counts(session)
            assert rag_first.rag_indexed_documents == len(first.documents)
            assert counts_after_rag_first["document_chunks"] > 0
            assert counts_after_rag_first["experience_extraite"] > 0

            # 2e lancement avec `--with-rag-index` : zéro doublon de chunks ou d'expériences.
            rag_second = seed_demo(session, settings=test_settings, with_rag_index=True)
            counts_after_rag_second = _table_row_counts(session)
            assert rag_second.rag_indexed_documents == 0
            assert counts_after_rag_second == counts_after_rag_first

        # Vérifie que les 6 comptes se connectent via `/auth/login` (zéro endpoint démo).
        app = create_app(test_settings)
        app.dependency_overrides[get_settings] = lambda: test_settings
        with TestClient(app) as client:
            assert client.get("/api/auth/demo-personas").status_code == 404
            for email in (
                "nassim@doxa.dz",
                "samira@doxa.dz",
                "ines@doxa.dz",
                "eval.interne@doxa.dz",
                "mehdi@doxa.dz",
                "sarah@example.com",
            ):
                login_resp = client.post(
                    "/api/auth/login",
                    json={"email": email, "password": DEFAULT_DEMO_PASSWORD},
                )
                assert login_resp.status_code == 200, f"Échec login {email}"
                assert login_resp.json()["access_token"]
    finally:
        _truncate_all_tables()


# ---------------------------------------------------------------------------
# 3. Acte 1 (45 s) — Samira (DRH) & Nassim (Manager Commercial Oran x2 / Tlemcen x1)
# ---------------------------------------------------------------------------


def test_e2e_act1_samira_nassim_precision_versioning_and_cabinet_strategy(
    e2e_env: E2EContext,
) -> None:
    client = e2e_env.client
    demande_comm_id = e2e_env.summary.demandes["commercial_nassim"]

    nassim_headers = _login_headers(client, "nassim@doxa.dz")
    samira_headers = _login_headers(client, "samira@doxa.dz")
    ines_headers = _login_headers(client, "ines@doxa.dz")

    # 1) Nassim consulte sa demande Commercial : PRECISION_DEMANDEE (≠ REFUSEE) + 3 critères.
    detail_resp = client.get(f"/api/demandes/{demande_comm_id}", headers=nassim_headers)
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["statut"] == "PRECISION_DEMANDEE"
    assert detail["est_refusee"] is False
    assert len(detail["precisions"]) == 2
    v1 = detail["versions"][0]
    assert v1["nb_postes"] == 3
    assert v1["lieux_json"] == [
        {"wilaya": "Oran", "nb_postes": 2},
        {"wilaya": "Tlemcen", "nb_postes": 1},
    ]
    assert [c["libelle"] for c in v1["criteres"]] == [
        "Maîtrise FR/EN",
        "Expérience commerciale",
        "Outils CRM",
    ]
    assert [c["categorie"] for c in v1["criteres"]] == [
        "INDISPENSABLE",
        "FORMABLE",
        "FORMABLE",
    ]

    # 2) Nassim répond aux questions de Samira -> crée v2 sans écraser v1, passe EN_EXAMEN_DRH.
    repondre_resp = client.post(
        f"/api/demandes/{demande_comm_id}/repondre-precisions",
        headers=nassim_headers,
        json={
            "reponses": [
                {
                    "precision_id": detail["precisions"][0]["id"],
                    "reponse": "Oui, confirmé : un profil junior dynamique sera formé en interne.",
                },
                {
                    "precision_id": detail["precisions"][1]["id"],
                    "reponse": "Répartition confirmée : 2 postes à Oran et 1 poste à Tlemcen.",
                },
            ],
            "nouvelle_version": {
                "cause": "hausse_activite",
                "justification": (
                    "Confirmation DRH : 2 postes Oran + 1 poste Tlemcen, profil junior "
                    "formable sur l'expérience commerciale et le CRM."
                ),
                "intitule": v1["intitule"],
                "missions": v1["missions"],
                "responsabilites": v1["responsabilites"],
                "nb_postes": 3,
                "lieux": [
                    {"wilaya": "Oran", "nb_postes": 2},
                    {"wilaya": "Tlemcen", "nb_postes": 1},
                ],
                "experience_min_mois": 12,
                "langues": [
                    {"langue": "Français", "niveau": "C1", "categorie": "INDISPENSABLE"},
                    {"langue": "Anglais", "niveau": "B2", "categorie": "INDISPENSABLE"},
                ],
                "type_contrat": "CDI",
                "criteres": [
                    {
                        "libelle": "Maîtrise FR/EN",
                        "categorie": "INDISPENSABLE",
                        "rang": 1,
                        "poids": "50.00",
                        "mode_verification": "entretien",
                    },
                    {
                        "libelle": "Expérience commerciale",
                        "categorie": "FORMABLE",
                        "rang": 2,
                        "poids": "33.33",
                        "mode_verification": "cv",
                    },
                    {
                        "libelle": "Outils CRM",
                        "categorie": "FORMABLE",
                        "rang": 3,
                        "poids": "16.67",
                        "mode_verification": "mise_en_situation",
                    },
                ],
            },
        },
    )
    assert repondre_resp.status_code == 200, repondre_resp.text
    after_reply = repondre_resp.json()
    assert after_reply["statut"] == "EN_EXAMEN_DRH"
    assert after_reply["version_courante"] == 2
    assert len(after_reply["versions"]) == 2

    # 3) Samira valide -> fige v2 (`locked_at` non nul) et passe OFFRE_EN_PREPARATION.
    valider_resp = client.post(
        f"/api/demandes/{demande_comm_id}/examiner",
        headers=samira_headers,
        json={"decision": "VALIDER", "motif": "Précisions complètes, lancement autorisé."},
    )
    assert valider_resp.status_code == 200, valider_resp.text
    validated = valider_resp.json()
    assert validated["statut"] == "OFFRE_EN_PREPARATION"
    assert validated["versions"][-1]["locked_at"] is not None

    # 4) Inès rédige l'offre v1 et propose une stratégie avec cabinet -> Samira valide.
    create_offer_resp = client.post(
        f"/api/demandes/{demande_comm_id}/offres",
        headers=ines_headers,
        json={
            "intitule": "Chargé de Clientèle B2B (Oran / Tlemcen)",
            "missions": "Développement et suivi portefeuille clients B2B Oran & Tlemcen.",
            "lieu": "Oran (x2) / Tlemcen (x1)",
            "qualifications": (
                "Maîtrise FR/EN indispensable ; expérience commerciale & CRM formables."
            ),
            "conditions": "CDI + variable commercial.",
            "pieces_requises": ["cv"],
        },
    )
    assert create_offer_resp.status_code == 201, create_offer_resp.text
    new_offre_id = create_offer_resp.json()["id"]

    strat_resp = client.post(
        f"/api/offres/{new_offre_id}/strategie",
        headers=ines_headers,
        json={
            "canaux": ["DIFFUSION_INTERNE", "PLATEFORME_EMPLOI", "CABINET_SPECIALISE"],
            "justification": "Recrutement multi-wilayas nécessitant un relais local sur Oran.",
            "cabinet_nom_ou_type": "Oran Commercial Talent",
            "motif_penurie": "Tension sur les profils commerciaux bilingues FR/EN à Oran/Tlemcen.",
            "delai_budget_indicatif": "3 semaines / 12 % brut annuel",
        },
    )
    assert strat_resp.status_code == 201, strat_resp.text
    assert strat_resp.json()["statut"] == "STRATEGIE_A_VALIDER"

    val_strat_resp = client.post(
        f"/api/offres/{new_offre_id}/strategie/valider",
        headers=samira_headers,
        json={"decision": "VALIDER"},
    )
    assert val_strat_resp.status_code == 200, val_strat_resp.text
    assert val_strat_resp.json()["statut"] == "OUVERTE_PRESELECTION"


# ---------------------------------------------------------------------------
# 4. Acte 2 (1 min) — Inès (Recruteuse — 18 CV Data, pièges 2j, RAG pré-filtré)
# ---------------------------------------------------------------------------


def test_e2e_act2_ines_data_analyst_cockpit_trap_rejection_and_rag_corpus(
    e2e_env: E2EContext,
) -> None:
    client = e2e_env.client
    offre_data_id = e2e_env.summary.offres["data_analyst"]
    ines_headers = _login_headers(client, "ines@doxa.dz")

    # 1) Liste paginée des 18 CV avec filtres multi-canaux et scores déterministes.
    list_resp = client.get(
        f"/api/offres/{offre_data_id}/candidatures?page=1&page_size=25&sort_by=score_total&sort_dir=desc",
        headers=ines_headers,
    )
    assert list_resp.status_code == 200, list_resp.text
    page = list_resp.json()
    assert page["total"] == 18
    canaux = {item["canal_source"] for item in page["items"]}
    assert canaux == {"INTERNE", "PLATEFORME", "RESEAU_PRO", "CABINET"}
    # Les 3 meilleurs scores sont bien nos 3 vrais profils bancaires + Power BI.
    top3_emails = {item["candidat"]["email"] for item in page["items"][:3]}
    assert top3_emails == {
        "amina.boudiaf@candidat.dz",
        "karim.mansouri@candidat.dz",
        "lydia.khelifi@doxa.dz",
    }

    # 2) Rejet d'un candidat piège « formation 2 jours » : 422 sans motif, 201 avec motif (RG-15).
    walid_cand_id = e2e_env.summary.candidatures["walid.benali@candidat.dz"]
    no_motif_resp = client.post(
        f"/api/candidatures/{walid_cand_id}/transition",
        headers=ines_headers,
        json={"vers": "ECARTEE"},
    )
    assert no_motif_resp.status_code == 422

    with_motif_resp = client.post(
        f"/api/candidatures/{walid_cand_id}/transition",
        headers=ines_headers,
        json={
            "vers": "ECARTEE",
            "motif_explicite": "Uniquement formation Power BI de 2 jours sans projet bancaire.",
        },
    )
    assert with_motif_resp.status_code == 201, with_motif_resp.text
    assert with_motif_resp.json()["vers"] == "ECARTEE"

    # 3) Vérification du corpus RAG pré-filtré ABAC (pgvector + tsvector + experience_extraite) :
    #    distingue les 3 vrais profils bancaires + Power BI des 3 pièges « formation 2 jours »
    #    et retourne 0 résultat (`NOT_FOUND`) sur une question hors sujet.
    with Session(get_engine()) as session:
        ines_user = session.get(User, e2e_env.summary.users["ines"])
        assert ines_user is not None
        ines_accessible_ids = get_accessible_candidature_ids(session, ines_user)
        assert len(ines_accessible_ids) >= 18
        # L'offre historique clôturée est exclue du périmètre actif d'Inès.
        assert e2e_env.summary.candidatures["historical_omar"] not in ines_accessible_ids

        # Requête structurée RAG : expérience pro secteur bancaire + Power BI (>= 12 mois).
        bank_exp_cand_ids = sorted(
            set(
                session.exec(
                    select(ExperienceExtraite.candidature_id).where(
                        col(ExperienceExtraite.candidature_id).in_(ines_accessible_ids),
                        ExperienceExtraite.type == "experience_pro",
                        ExperienceExtraite.secteur == "banque",
                        col(ExperienceExtraite.duree_mois) >= 12,
                    )
                ).all()
            )
        )
        expected_bank_ids = sorted(
            [
                e2e_env.summary.candidatures["amina.boudiaf@candidat.dz"],
                e2e_env.summary.candidatures["karim.mansouri@candidat.dz"],
                e2e_env.summary.candidatures["lydia.khelifi@doxa.dz"],
            ]
        )
        assert bank_exp_cand_ids == expected_bank_ids

        # Les 3 pièges « formation 2 jours » sont typés `formation` avec `duree_mois == 0`.
        trap_ids = sorted(
            [
                e2e_env.summary.candidatures["walid.benali@candidat.dz"],
                e2e_env.summary.candidatures["nesrine.haddad@candidat.dz"],
                e2e_env.summary.candidatures["sofiane.merabet@candidat.dz"],
            ]
        )
        trap_exps = session.exec(
            select(ExperienceExtraite).where(
                col(ExperienceExtraite.candidature_id).in_(trap_ids),
                ExperienceExtraite.type == "formation",
            )
        ).all()
        assert len(trap_exps) == 3
        assert all(exp.duree_mois == 0 for exp in trap_exps)

        # Requête plein texte hors sujet sur `document_chunks.tsv` -> 0 résultat (NOT_FOUND).
        off_topic_chunks = session.exec(
            select(DocumentChunk.id).where(
                col(DocumentChunk.candidature_id).in_(ines_accessible_ids),
                DocumentChunk.tsv.op("@@")(
                    func.plainto_tsquery("french", "chirurgie cardiaque kubernetes rust embarque")
                ),
            )
        ).all()
        assert off_topic_chunks == []


# ---------------------------------------------------------------------------
# 5. Acte 3 (1 min 15) — Karim (Évaluateur interne : planification, conflits, emails)
# ---------------------------------------------------------------------------


def test_e2e_act3_karim_evaluateur_interne_scheduling_conflicts_and_emails(
    e2e_env: E2EContext,
) -> None:
    client = e2e_env.client
    karim_headers = _login_headers(client, "eval.interne@doxa.dz")
    pbi_comp_id = e2e_env.summary.competences["Power BI"]
    yasmine_id = e2e_env.summary.users["yasmine"]
    meriem_cand_id = e2e_env.summary.candidatures["meriem.chabane@candidat.dz"]
    farid_cand_id = e2e_env.summary.candidatures["farid.ouali@doxa.dz"]

    # 1) Recherche des évaluateurs compétents Power BI (Mehdi, Yasmine, Amine).
    evals_resp = client.get(
        f"/api/organisation/evaluateurs?competence_id={pbi_comp_id}",
        headers=karim_headers,
    )
    assert evals_resp.status_code == 200, evals_resp.text
    evaluator_emails = {item["email"] for item in evals_resp.json()["items"]}
    assert {"mehdi@doxa.dz", "yasmine@doxa.dz", "amine@doxa.dz"}.issubset(evaluator_emails)

    # 2) Planification d'un entretien mercredi matin avec Yasmine + 2 plages Option B.
    slot_start = datetime(
        DEMO_WEDNESDAY.year, DEMO_WEDNESDAY.month, DEMO_WEDNESDAY.day, 10, 0, tzinfo=UTC
    )
    slot_end = slot_start + timedelta(minutes=45)
    alt_start = slot_start + timedelta(hours=2)
    alt_end = alt_start + timedelta(minutes=45)

    e2e_env.mailer.sent.clear()
    create_resp = client.post(
        "/api/entretiens",
        headers=karim_headers,
        json={
            "candidature_id": meriem_cand_id,
            "type": "technique",
            "duree_minutes": 45,
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.dz/meriem-chabane",
            "debut": slot_start.isoformat(),
            "fin": slot_end.isoformat(),
            "consignes_candidat": "Préparez un cas Power BI + Python.",
            "proposed_slots": [
                {"debut": slot_start.isoformat(), "fin": slot_end.isoformat(), "is_primary": True},
                {"debut": alt_start.isoformat(), "fin": alt_end.isoformat(), "is_primary": False},
            ],
            "assignments": [{"evaluator_id": yasmine_id}],
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    assert created["candidate_slot_token"]
    assert len(created["proposed_slots"]) == 2

    # Vérifie l'envoi réel d'emails de convocation (candidat + copie évaluateur).
    recipients = {mail.recipient_email for mail in e2e_env.mailer.sent}
    assert "meriem.chabane@candidat.dz" in recipients
    assert "yasmine@doxa.dz" in recipients

    # 3) Tentative de double réservation sur le même créneau de Yasmine -> 409 Conflict !
    conflict_resp = client.post(
        "/api/entretiens",
        headers=karim_headers,
        json={
            "candidature_id": farid_cand_id,
            "type": "technique",
            "duree_minutes": 45,
            "modalite": "visio",
            "lieu_ou_lien": "https://meet.doxa.dz/farid-conflit",
            "debut": slot_start.isoformat(),
            "fin": slot_end.isoformat(),
            "assignments": [{"evaluator_id": yasmine_id}],
        },
    )
    assert conflict_resp.status_code == 409

    # 4) Ajout des questions ciblées post-validation (Agent A7 / Copilote A9).
    prep_resp = client.put(
        f"/api/entretiens/{created['id']}/preparation",
        headers=karim_headers,
        json={
            "consignes_candidat": "Présentation de 10 min sur vos pipelines Python + Power BI.",
            "evaluations": [
                {
                    "evaluator_id": yasmine_id,
                    "questions_json": [
                        {
                            "competence": "Power BI en production",
                            "type": "TECHNIQUE",
                            "question": (
                                "Comment gérez-vous la performance DAX sur des volumes "
                                "supply chain ?"
                            ),
                        }
                    ],
                }
            ],
        },
    )
    assert prep_resp.status_code == 200, prep_resp.text
    assert len(prep_resp.json()["assignments"][0]["questions_json"]) == 1


# ---------------------------------------------------------------------------
# 6. Acte 4 (1 min) — Mehdi : 403 campagne clôturée 6 mois + Désistement d'urgence mardi
# ---------------------------------------------------------------------------


def test_e2e_act4_mehdi_403_revocation_6m_campaign_and_emergency_withdrawal(
    e2e_env: E2EContext,
) -> None:
    client = e2e_env.client
    mehdi_headers = _login_headers(client, "mehdi@doxa.dz")
    karim_headers = _login_headers(client, "eval.interne@doxa.dz")
    yasmine_headers = _login_headers(client, "yasmine@doxa.dz")

    # 1) ANTI-FAILLE MEHDI : accès refusé (403 Forbidden) sur le CV de la campagne clôturée 6 mois.
    omar_doc_id = e2e_env.summary.documents["20_omar_talebi_historique_cloture.pdf"]
    forbidden_resp = client.get(f"/api/documents/{omar_doc_id}/download", headers=mehdi_headers)
    assert forbidden_resp.status_code == 403

    # Vérifie que le refus est tracé dans `audit_logs` et que le RAG exclut ces dossiers.
    with Session(get_engine()) as session:
        denied_log = session.exec(
            select(AuditLog).where(
                AuditLog.action == "document.access_denied",
                AuditLog.entity_id == omar_doc_id,
                AuditLog.actor_id == e2e_env.summary.users["mehdi"],
            )
        ).first()
        assert denied_log is not None

        mehdi_user = session.get(User, e2e_env.summary.users["mehdi"])
        assert mehdi_user is not None
        mehdi_scope = get_accessible_candidature_ids(session, mehdi_user)
        assert e2e_env.summary.candidatures["historical_omar"] not in mehdi_scope
        assert e2e_env.summary.candidatures["historical_leila"] not in mehdi_scope
        # En revanche, ses 5 candidats actifs du mardi sont bien accessibles avant désistement.
        amina_cand_id = e2e_env.summary.candidatures["amina.boudiaf@candidat.dz"]
        assert amina_cand_id in mehdi_scope

    # Mehdi télécharge légitimement le CV d'Amina avant son désistement.
    amina_doc_id = e2e_env.summary.documents["01_amina_boudiaf_data_banque_powerbi.pdf"]
    ok_download = client.get(f"/api/documents/{amina_doc_id}/download", headers=mehdi_headers)
    assert ok_download.status_code == 200
    assert ok_download.content.startswith(b"%PDF-1.4")

    # 2) Mehdi vérifie ses 5 entretiens mardi après-midi puis déclare un désistement d'urgence.
    tuesday_list = client.get(
        f"/api/entretiens?date={DEMO_TUESDAY.isoformat()}",
        headers=mehdi_headers,
    )
    assert tuesday_list.status_code == 200
    assert tuesday_list.json()["total"] == 5

    e2e_env.mailer.sent.clear()
    desist_resp = client.post(
        "/api/entretiens/desistement",
        headers=mehdi_headers,
        json={
            "debut": datetime(
                DEMO_TUESDAY.year, DEMO_TUESDAY.month, DEMO_TUESDAY.day, 12, 0, tzinfo=UTC
            ).isoformat(),
            "fin": datetime(
                DEMO_TUESDAY.year, DEMO_TUESDAY.month, DEMO_TUESDAY.day, 18, 0, tzinfo=UTC
            ).isoformat(),
            "motif": "Urgence client production bancaire — impossible d'assurer mardi après-midi.",
        },
    )
    assert desist_resp.status_code == 200, desist_resp.text
    desist_body = desist_resp.json()
    assert len(desist_body["impacted_entretiens"]) == 5

    # Emails immédiats envoyés aux 5 candidats impactés + coordinateur Karim.
    sent_recipients = {mail.recipient_email for mail in e2e_env.mailer.sent}
    assert "amina.boudiaf@candidat.dz" in sent_recipients
    assert "karim.mansouri@candidat.dz" in sent_recipients
    assert "eval.interne@doxa.dz" in sent_recipients

    # Révocation temps réel : Mehdi n'a PLUS accès au CV d'Amina après désistement -> 403 !
    revoked_download = client.get(f"/api/documents/{amina_doc_id}/download", headers=mehdi_headers)
    assert revoked_download.status_code == 403

    # 3) Karim reprogramme immédiatement l'entretien d'Amina sur Yasmine (libre mardi après-midi!).
    amina_ent_id = e2e_env.summary.entretiens["mehdi_1"]
    tue_1230 = datetime(DEMO_TUESDAY.year, DEMO_TUESDAY.month, DEMO_TUESDAY.day, 12, 30, tzinfo=UTC)
    tue_1315 = tue_1230 + timedelta(minutes=45)
    resched_resp = client.post(
        f"/api/entretiens/{amina_ent_id}/reprogrammer",
        headers=karim_headers,
        json={
            "debut": tue_1230.isoformat(),
            "fin": tue_1315.isoformat(),
            "motif": "Remplacement au même créneau par Yasmine (disponible mardi après-midi).",
            "assignments": [{"evaluator_id": e2e_env.summary.users["yasmine"]}],
        },
    )
    assert resched_resp.status_code == 200, resched_resp.text
    assert resched_resp.json()["statut"] == "REPROGRAMME"

    # Yasmine (nouvelle évaluatrice assignée) peut télécharger le CV d'Amina ; Mehdi reste à 403.
    assert (
        client.get(f"/api/documents/{amina_doc_id}/download", headers=yasmine_headers).status_code
        == 200
    )
    assert (
        client.get(f"/api/documents/{amina_doc_id}/download", headers=mehdi_headers).status_code
        == 403
    )


# ---------------------------------------------------------------------------
# 7. Acte 5 (1 min) — Sarah (Multi-candidatures + Option B jeudi 10h)
#    + Désaccord Manager vs DRH + Arbitrage DRH + Timeline d'audit Samira
# ---------------------------------------------------------------------------


def test_e2e_act5_sarah_option_b_disagreement_drh_override_and_audit_timeline(
    e2e_env: E2EContext,
) -> None:
    client = e2e_env.client
    sarah_headers = _login_headers(client, "sarah@example.com")
    nadia_headers = _login_headers(client, "nadia@doxa.dz")
    ines_headers = _login_headers(client, "ines@doxa.dz")
    sonia_headers = _login_headers(client, "sonia.mgr@doxa.dz")
    samira_headers = _login_headers(client, "samira@doxa.dz")
    mehdi_headers = _login_headers(client, "mehdi@doxa.dz")

    # 1) Suivi multi-candidatures de Sarah (2 offres, statuts indépendants).
    me_cands_resp = client.get("/api/me/candidatures", headers=sarah_headers)
    assert me_cands_resp.status_code == 200, me_cands_resp.text
    me_cands = me_cands_resp.json()
    assert me_cands["total"] == 2
    statuts_by_offre = {item["offre_id"]: item["statut"] for item in me_cands["items"]}
    assert statuts_by_offre[e2e_env.summary.offres["marketing_digital"]] == "PRESELECTIONNEE"
    assert statuts_by_offre[e2e_env.summary.offres["communication"]] == "ENTRETIEN_PLANIFIE"

    # Historique email de Sarah (convocation initiale visible).
    sarah_notifs = client.get("/api/notifications/me", headers=sarah_headers)
    assert sarah_notifs.status_code == 200
    assert sarah_notifs.json()["total"] >= 1

    # 2) Option B (zéro saisie libre) : Sarah sélectionne la plage JEUDI 10h00 via son lien email !
    sarah_ent_id = e2e_env.summary.entretiens["sarah_comm"]
    sarah_ent_detail = client.get(f"/api/entretiens/{sarah_ent_id}", headers=sarah_headers)
    assert sarah_ent_detail.status_code == 200
    slots = sarah_ent_detail.json()["proposed_slots"]
    assert len(slots) == 3

    thursday_slot = next(
        s for s in slots if s["debut"].startswith(f"{DEMO_THURSDAY.isoformat()}T10:00")
    )
    assert e2e_env.summary.sarah_slot_token is not None

    # Rejet d'une date libre (extra_forbidden -> 422) et d'un slot inexistant (404).
    free_date_resp = client.post(
        f"/api/entretiens/{sarah_ent_id}/candidat-reponse",
        json={
            "action": "CHOISIR_PLAGE",
            "proposed_slot_id": thursday_slot["id"],
            "debut": "2026-12-25T15:00:00Z",
            "token": e2e_env.summary.sarah_slot_token,
        },
    )
    assert free_date_resp.status_code == 422

    invalid_slot_resp = client.post(
        f"/api/entretiens/{sarah_ent_id}/candidat-reponse",
        json={
            "action": "CHOISIR_PLAGE",
            "proposed_slot_id": 999999,
            "token": e2e_env.summary.sarah_slot_token,
        },
    )
    assert invalid_slot_resp.status_code in {404, 422}

    # Sélection valide de la plage jeudi 10h00 via le lien email sécurisé (sans JWT).
    e2e_env.mailer.sent.clear()
    choose_resp = client.post(
        f"/api/entretiens/{sarah_ent_id}/candidat-reponse",
        json={
            "action": "CHOISIR_PLAGE",
            "proposed_slot_id": thursday_slot["id"],
            "token": e2e_env.summary.sarah_slot_token,
        },
    )
    assert choose_resp.status_code == 200, choose_resp.text
    chosen = choose_resp.json()
    assert chosen["statut"] == "CONFIRME"
    assert chosen["debut"].startswith(f"{DEMO_THURSDAY.isoformat()}T10:00")

    # Vérifie la notification email de changement de plage (annulation ancien + confirmation jeudi).
    assert any(mail.recipient_email == "sarah@example.com" for mail in e2e_env.mailer.sent)

    # Le jeton email à usage unique ne peut pas être rejoué.
    replay_resp = client.post(
        f"/api/entretiens/{sarah_ent_id}/candidat-reponse",
        json={
            "action": "CONFIRMER",
            "token": e2e_env.summary.sarah_slot_token,
        },
    )
    assert replay_resp.status_code in {401, 403, 409}

    # 3) Nadia soumet sa grille d'évaluation sur Sarah -> révocation immédiate de son accès CV !
    comm_offre_id = e2e_env.summary.offres["communication"]
    sarah_comm_cand_id = e2e_env.summary.candidatures["sarah_communication"]
    sarah_comm_doc_id = e2e_env.summary.documents["sarah_communication_cv"]

    # Avant soumission, Nadia accède au CV de Sarah.
    assert (
        client.get(
            f"/api/documents/{sarah_comm_doc_id}/download", headers=nadia_headers
        ).status_code
        == 200
    )

    criteres_resp = client.get(f"/api/offres/{comm_offre_id}/criteres", headers=ines_headers)
    assert criteres_resp.status_code == 200
    comm_crit_ids = [c["id"] for c in criteres_resp.json()["criteres"]]

    submit_eval_resp = client.post(
        f"/api/entretiens/{sarah_ent_id}/evaluation/soumettre",
        headers=nadia_headers,
        json={
            "appreciation_generale": "Très bonne maîtrise éditoriale et gestion de crise.",
            "recommandation": "favorable",
            "notes": [
                {
                    "critere_id": cid,
                    "note": 5 if idx == 0 else 4,
                    "observation": "Exemples concrets et structurés en entretien.",
                }
                for idx, cid in enumerate(comm_crit_ids)
            ],
        },
    )
    assert submit_eval_resp.status_code == 200, submit_eval_resp.text
    assert submit_eval_resp.json()["cv_access_revoked"] is True

    # Immédiatement après soumission, Nadia reçoit 403 sur le CV de Sarah !
    assert (
        client.get(
            f"/api/documents/{sarah_comm_doc_id}/download", headers=nadia_headers
        ).status_code
        == 403
    )

    # 4) Inès transmet la synthèse -> Désaccord Manager (Sonia) vs DRH (Samira) -> Override DRH.
    trans_resp = client.post(
        f"/api/offres/{comm_offre_id}/synthese/transmettre",
        headers=ines_headers,
    )
    assert trans_resp.status_code == 201, trans_resp.text

    mgr_avis_resp = client.post(
        f"/api/offres/{comm_offre_id}/decision/avis",
        headers=sonia_headers,
        json={
            "avis": "RETENIR",
            "candidature_ids": [sarah_comm_cand_id],
            "motif": "Sarah est opérationnelle immédiatement sur la communication corporate.",
        },
    )
    assert mgr_avis_resp.status_code == 201, mgr_avis_resp.text

    drh_avis_resp = client.post(
        f"/api/offres/{comm_offre_id}/decision/avis",
        headers=samira_headers,
        json={
            "avis": "NE_RETENIR_PERSONNE",
            "candidature_ids": [],
            "motif": "Réserve budgétaire temporaire sur le périmètre communication.",
        },
    )
    assert drh_avis_resp.status_code == 201, drh_avis_resp.text
    assert drh_avis_resp.json()["statut"] == "DESACCORD_A_ARBITRER"

    # Tentative de décision unilatérale DRH SANS motif -> 422 obligatoire !
    override_no_motif = client.post(
        f"/api/offres/{comm_offre_id}/decision/cloturer",
        headers=samira_headers,
        json={
            "action": "CLOTURER_RETENUE",
            "decision_mode": "DRH_UNILATERAL_OVERRIDE",
            "candidature_ids_retenues": [sarah_comm_cand_id],
        },
    )
    assert override_no_motif.status_code == 422

    # Arbitrage DRH motivé (`DRH_UNILATERAL_OVERRIDE`) -> clôture + email décision à Sarah !
    e2e_env.mailer.sent.clear()
    override_ok = client.post(
        f"/api/offres/{comm_offre_id}/decision/cloturer",
        headers=samira_headers,
        json={
            "action": "CLOTURER_RETENUE",
            "decision_mode": "DRH_UNILATERAL_OVERRIDE",
            "candidature_ids_retenues": [sarah_comm_cand_id],
            "motif_arbitrage": (
                "Arbitrage DRH après déblocage budgétaire direction : recrutement de Sarah validé."
            ),
        },
    )
    assert override_ok.status_code == 200, override_ok.text
    closed_body = override_ok.json()
    assert closed_body["offre_statut"] == "CLOTUREE_RETENUE"
    assert closed_body["decision"]["decision_mode"] == "DRH_UNILATERAL_OVERRIDE"
    assert closed_body["candidatures_retenues_ids"] == [sarah_comm_cand_id]
    assert any(mail.recipient_email == "sarah@example.com" for mail in e2e_env.mailer.sent)

    # 5) Timeline d'audit DRH (Samira) sur la campagne historique 6 mois (v1/v2) + isolation RBAC.
    hist_offre_id = e2e_env.summary.offres["historical_s1"]
    hist_synthese = client.get(f"/api/offres/{hist_offre_id}/synthese", headers=samira_headers)
    assert hist_synthese.status_code == 200, hist_synthese.text
    assert hist_synthese.json()["version_mismatch_detected"] is True
    assert len(hist_synthese.json()["versions_comparees"]) == 2

    timeline_resp = client.get(
        f"/api/audit/timeline?offre_id={hist_offre_id}&order=asc&limit=50",
        headers=samira_headers,
    )
    assert timeline_resp.status_code == 200, timeline_resp.text
    timeline_actions = [item["action"] for item in timeline_resp.json()["items"]]
    assert "demande.validee" in timeline_actions
    assert "demande.nouvelle_version" in timeline_actions
    assert "evaluation.soumise" in timeline_actions
    assert "decision.cloturer" in timeline_actions

    # Timeline de l'offre Communication trace bien l'arbitrage unilatéral DRH.
    comm_timeline = client.get(
        f"/api/audit/timeline?offre_id={comm_offre_id}&order=asc&limit=50",
        headers=samira_headers,
    )
    assert comm_timeline.status_code == 200
    assert any(
        item["action"] == "decision.override_drh"
        and item["decision_mode"] == "DRH_UNILATERAL_OVERRIDE"
        for item in comm_timeline.json()["items"]
    )

    # RBAC strict sur l'audit : Mehdi (évaluateur) et Sarah (candidate) reçoivent 403 Forbidden !
    assert client.get("/api/audit/timeline", headers=mehdi_headers).status_code == 403
    assert client.get("/api/audit/timeline", headers=sarah_headers).status_code == 403
