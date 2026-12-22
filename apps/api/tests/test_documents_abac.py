"""Tests sécurité & ABAC du module documents (BE-07 / issue #8, Anti-faille Mehdi)."""

import io
import secrets
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from recrutement_api.core.config import PUBLIC_WEB_DIR, Settings, get_settings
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
    Demande,
    DemandeCause,
    DemandeStatus,
    FicheVersion,
)
from recrutement_api.modules.documents import (
    EMBEDDING_DIMENSION,
    MAX_DOCUMENT_SIZE_BYTES,
    DocumentMime,
    DocumentType,
    ExperienceType,
    check_document_access,
    get_accessible_candidature_ids,
)
from recrutement_api.modules.documents.errors import (
    DocumentNotFoundError,
    DocumentTooLargeError,
    DocumentUnsupportedMediaTypeError,
    DocumentValidationError,
)
from recrutement_api.modules.documents.models import Document, DocumentChunk, ExperienceExtraite
from recrutement_api.modules.documents.storage import (
    detect_verified_mime,
    generate_storage_key,
    resolve_storage_path,
    sanitize_display_filename,
)
from recrutement_api.modules.offres.models import Offre, OffreStatus
from recrutement_api.modules.organisation.models import Department

SAMPLE_PDF_BYTES = (
    b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
    b"% CV Data Analyst Power BI Banque 4 ans\n%%EOF\n"
)
SAMPLE_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + b"\x00" * 16
SAMPLE_JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def _make_valid_docx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr("word/document.xml", "<w:document><w:body>CV Test</w:body></w:document>")
    return buf.getvalue()


def _make_zip_without_word_xml() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("readme.txt", "Pas un DOCX")
    return buf.getvalue()


def _make_zip_with_traversal() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr("../evil.txt", "traversal")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 1. Tests unitaires (validation MIME réel, taille 10 Mo, stockage UUID)
# ---------------------------------------------------------------------------


def test_detect_verified_mime_accepts_real_formats_and_rejects_spoofed_content() -> None:
    assert detect_verified_mime(SAMPLE_PDF_BYTES) == DocumentMime.PDF
    assert detect_verified_mime(_make_valid_docx_bytes()) == DocumentMime.DOCX
    assert detect_verified_mime(SAMPLE_PNG_BYTES) == DocumentMime.PNG
    assert detect_verified_mime(SAMPLE_JPEG_BYTES) == DocumentMime.JPEG

    with pytest.raises(DocumentValidationError) as empty_exc:
        detect_verified_mime(b"")
    assert empty_exc.value.status_code == 422
    assert empty_exc.value.code == "DOCUMENT_EMPTY"

    with pytest.raises(DocumentTooLargeError) as large_exc:
        detect_verified_mime(SAMPLE_PDF_BYTES + b"A" * MAX_DOCUMENT_SIZE_BYTES)
    assert large_exc.value.status_code == 413
    assert large_exc.value.code == "DOCUMENT_TOO_LARGE"

    for payload in (
        b"<html><script>alert(1)</script></html>",
        b"MZ\x90\x00\x03\x00\x00\x00PE_EXE_FAKE_PDF",
        b"Just plain text renamed to .pdf",
        _make_zip_without_word_xml(),
        _make_zip_with_traversal(),
    ):
        with pytest.raises(DocumentUnsupportedMediaTypeError) as mime_exc:
            detect_verified_mime(payload)
        assert mime_exc.value.status_code == 415


def test_storage_uuid_key_and_path_traversal_guards(tmp_path: Path) -> None:
    key = generate_storage_key(DocumentMime.PDF)
    assert key.endswith(".pdf")
    assert ".." not in key
    resolved = resolve_storage_path(tmp_path, key)
    assert resolved.is_relative_to(tmp_path.resolve())

    for bad_key in ("../etc/passwd", "/etc/passwd", "plain_filename.pdf", "aa/bb/../../x.pdf"):
        with pytest.raises(DocumentNotFoundError):
            resolve_storage_path(tmp_path, bad_key)

    assert sanitize_display_filename('../../CV_Mehdi "2026"\r\n.pdf', mime=DocumentMime.PDF) == (
        "CV_Mehdi 2026.pdf"
    )
    assert sanitize_display_filename("C:\\Users\\mehdi\\cv_final.pdf", mime=DocumentMime.PDF) == (
        "cv_final.pdf"
    )
    assert sanitize_display_filename(None, mime=DocumentMime.DOCX) == "document.docx"

    with pytest.raises(ValueError, match="dossier public"):
        Settings(
            app_env="test",
            database_url=get_settings().database_url,
            jwt_secret=secrets.token_urlsafe(48),
            document_storage_dir=str(PUBLIC_WEB_DIR),
        )


# ---------------------------------------------------------------------------
# Fixtures PostgreSQL réelles (avec tables BE-08 `entretiens` / `evaluation_assignments`)
# ---------------------------------------------------------------------------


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


@dataclass(frozen=True)
class _SeedContext:
    storage_dir: Path
    drh: AuthenticatedUser
    recruteur: AuthenticatedUser
    manager_1: AuthenticatedUser
    manager_2: AuthenticatedUser
    eval_interne: AuthenticatedUser
    mehdi: AuthenticatedUser
    other_eval: AuthenticatedUser
    sarah_user: AuthenticatedUser
    other_cand_user: AuthenticatedUser
    offre_active_m1: int
    offre_active_m2: int
    offre_closed: int
    cand_active_assigned_mehdi: int  # PRESELECTIONNEE -> ENTRETIEN_PLANIFIE (offre active M1)
    cand_active_other_eval: int  # ENTRETIEN_PLANIFIE (offre active M1, autre évaluateur)
    cand_active_recue_m1: int  # RECUE (offre active M1)
    cand_active_ecartee_m1: int  # ECARTEE (offre active M1)
    cand_active_en_decision_m1: int  # EN_DECISION (offre active M1)
    cand_active_m2_presel: int  # PRESELECTIONNEE (offre active M2, autre manager)
    cand_closed_campaign: int  # EVALUEE (offre clôturée CLOTUREE_RETENUE)
    entretien_mehdi_id: int
    assignment_mehdi_id: int
    entretien_closed_id: int
    assignment_closed_id: int
    demande_m1_id: int


def _ensure_be08_tables(session: Session) -> bool:
    """Crée temporairement les tables BE-08 (DDL exact) si non encore migrées sur `main`."""
    conn = session.connection()
    already_exists = bool(
        conn.execute(
            text(
                "SELECT to_regclass('public.entretiens') IS NOT NULL "
                "AND to_regclass('public.evaluation_assignments') IS NOT NULL"
            )
        ).scalar()
    )
    if already_exists:
        return False

    conn.execute(
        text(
            """
            CREATE TABLE entretiens (
                id SERIAL PRIMARY KEY,
                candidature_id INTEGER NOT NULL,
                offre_id INTEGER NULL,
                offre_version_id INTEGER NOT NULL DEFAULT 1,
                type VARCHAR(32) NOT NULL DEFAULT 'technique',
                duree_minutes INTEGER NOT NULL DEFAULT 45,
                modalite VARCHAR(16) NOT NULL DEFAULT 'visio',
                lieu_ou_lien VARCHAR(500) NOT NULL DEFAULT 'https://meet.doxa.local/room',
                debut TIMESTAMPTZ NOT NULL,
                fin TIMESTAMPTZ NOT NULL,
                statut VARCHAR(32) NOT NULL DEFAULT 'CONFIRME',
                consignes_candidat TEXT NULL,
                organise_par INTEGER NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE TABLE evaluation_assignments (
                id SERIAL PRIMARY KEY,
                entretien_id INTEGER NOT NULL REFERENCES entretiens(id) ON DELETE CASCADE,
                evaluator_id INTEGER NOT NULL,
                critere_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
                questions_json JSONB NOT NULL DEFAULT '[]'::jsonb,
                status VARCHAR(16) NOT NULL DEFAULT 'ASSIGNEE'
            )
            """
        )
    )
    session.commit()
    return True


@pytest.fixture
def abac_env(app: FastAPI, tmp_path: Path) -> Iterator[tuple[TestClient, _SeedContext]]:
    engine = get_engine()
    suffix = secrets.token_hex(6)
    storage_dir = tmp_path / "private_documents"
    storage_dir.mkdir(parents=True, exist_ok=True)

    test_settings = Settings(
        app_env="test",
        database_url=get_settings().database_url,
        jwt_secret=secrets.token_urlsafe(48),
        document_storage_dir=str(storage_dir),
    )

    created_be08_tables = False
    created_dept_ids: list[int] = []
    created_user_ids: list[int] = []
    created_demande_ids: list[int] = []
    created_offre_ids: list[int] = []
    created_candidat_ids: list[int] = []
    created_candidature_ids: list[int] = []
    created_entretien_ids: list[int] = []

    with Session(engine) as session:
        created_be08_tables = _ensure_be08_tables(session)
        pw_hash = hash_password("TestPass!2026")

        dept_data = Department(code=f"DATA-{suffix}", nom=f"Data {suffix}")
        dept_mkt = Department(code=f"MKT-{suffix}", nom=f"Marketing {suffix}")
        session.add(dept_data)
        session.add(dept_mkt)
        session.flush()
        assert dept_data.id is not None
        assert dept_mkt.id is not None
        created_dept_ids.extend([dept_data.id, dept_mkt.id])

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
        m1_u = _make_user("nassim", UserRole.MANAGER, dept_data.id)
        m2_u = _make_user("karim", UserRole.MANAGER, dept_mkt.id)
        eval_int_u = _make_user("coord", UserRole.EVALUATEUR_INTERNE, None)
        mehdi_u = _make_user("mehdi", UserRole.EVALUATEUR, dept_data.id)
        other_eval_u = _make_user("adel", UserRole.EVALUATEUR, dept_data.id)
        sarah_u = _make_user("sarah", UserRole.CANDIDAT, None)
        other_cand_u = _make_user("youssef", UserRole.CANDIDAT, None)

        def _make_offre_chain(
            *,
            manager_id: int,
            dept_id: int,
            recruteur_id: int,
            offre_statut: OffreStatus,
            label: str,
        ) -> tuple[int, int]:
            dem = Demande(
                department_id=dept_id,
                manager_id=manager_id,
                statut=DemandeStatus.OFFRE_EN_PREPARATION.value,
                version_courante=1,
            )
            session.add(dem)
            session.flush()
            assert dem.id is not None
            created_demande_ids.append(dem.id)

            fv = FicheVersion(
                demande_id=dem.id,
                numero=1,
                cause=DemandeCause.CREATION_POSTE.value,
                justification="Besoin stratégique validé.",
                intitule=f"Poste {label}",
                missions="Missions principales",
                responsabilites="Responsabilités clés",
                nb_postes=1,
                experience_min_mois=24,
                author_id=manager_id,
                locked_at=datetime.now(UTC),
            )
            session.add(fv)
            session.flush()
            assert fv.id is not None

            offre = Offre(
                demande_id=dem.id,
                recruteur_id=recruteur_id,
                fiche_version_id=fv.id,
                statut=offre_statut.value,
                version_courante=1,
            )
            session.add(offre)
            session.flush()
            assert offre.id is not None
            created_offre_ids.append(offre.id)
            return dem.id, offre.id

        assert m1_u.id is not None
        assert m2_u.id is not None
        assert recruteur_u.id is not None
        assert eval_int_u.id is not None
        assert mehdi_u.id is not None
        assert other_eval_u.id is not None

        dem_m1_id, offre_m1_id = _make_offre_chain(
            manager_id=m1_u.id,
            dept_id=dept_data.id,
            recruteur_id=recruteur_u.id,
            offre_statut=OffreStatus.EN_EVALUATION,
            label="Data Analyst",
        )
        _, offre_m2_id = _make_offre_chain(
            manager_id=m2_u.id,
            dept_id=dept_mkt.id,
            recruteur_id=recruteur_u.id,
            offre_statut=OffreStatus.OUVERTE_PRESELECTION,
            label="Marketing Digital",
        )
        _, offre_closed_id = _make_offre_chain(
            manager_id=m1_u.id,
            dept_id=dept_data.id,
            recruteur_id=recruteur_u.id,
            offre_statut=OffreStatus.CLOTUREE_RETENUE,
            label="Campagne 6 Mois Cloturee",
        )

        def _make_candidat(tag: str, linked_user_id: int | None) -> int:
            c = Candidat(
                user_id=linked_user_id,
                email=f"cand-{tag}-{suffix}@example.com",
                nom=f"Nom{tag}",
                prenom=f"Prenom{tag}",
            )
            session.add(c)
            session.flush()
            assert c.id is not None
            created_candidat_ids.append(c.id)
            return c.id

        cand_p_sarah = _make_candidat("sarah", sarah_u.id)
        cand_p_other = _make_candidat("youssef", other_cand_u.id)
        cand_p_3 = _make_candidat("recue", None)
        cand_p_4 = _make_candidat("ecartee", None)
        cand_p_5 = _make_candidat("decision", None)

        def _make_candidature(
            candidat_id: int,
            offre_id: int,
            statut: StatutCandidature,
        ) -> int:
            cd = Candidature(
                candidat_id=candidat_id,
                offre_id=offre_id,
                canal_source=CanalSource.PLATEFORME.value,
                statut=statut.value,
            )
            session.add(cd)
            session.flush()
            assert cd.id is not None
            created_candidature_ids.append(cd.id)
            return cd.id

        c_mehdi = _make_candidature(cand_p_sarah, offre_m1_id, StatutCandidature.ENTRETIEN_PLANIFIE)
        c_other_eval = _make_candidature(
            cand_p_other, offre_m1_id, StatutCandidature.ENTRETIEN_PLANIFIE
        )
        c_recue = _make_candidature(cand_p_3, offre_m1_id, StatutCandidature.RECUE)
        c_ecartee = _make_candidature(cand_p_4, offre_m1_id, StatutCandidature.ECARTEE)
        c_decision = _make_candidature(cand_p_5, offre_m1_id, StatutCandidature.EN_DECISION)
        c_m2_presel = _make_candidature(
            cand_p_sarah, offre_m2_id, StatutCandidature.PRESELECTIONNEE
        )
        c_closed = _make_candidature(cand_p_other, offre_closed_id, StatutCandidature.EVALUEE)

        now = datetime.now(UTC)
        conn = session.connection()

        ent_mehdi_id = int(
            conn.execute(
                text(
                    """
                    INSERT INTO entretiens
                        (candidature_id, offre_id, offre_version_id, type, duree_minutes,
                         modalite, lieu_ou_lien, debut, fin, statut, organise_par)
                    VALUES
                        (:cid, :oid, 1, 'technique', 45, 'visio', 'https://meet.doxa.local/1',
                         :debut, :fin, 'CONFIRME', :org)
                    RETURNING id
                    """
                ),
                {
                    "cid": c_mehdi,
                    "oid": offre_m1_id,
                    "debut": now + timedelta(hours=2),
                    "fin": now + timedelta(hours=3),
                    "org": eval_int_u.id,
                },
            ).scalar_one()
        )
        created_entretien_ids.append(ent_mehdi_id)

        assign_mehdi_id = int(
            conn.execute(
                text(
                    """
                    INSERT INTO evaluation_assignments (entretien_id, evaluator_id, status)
                    VALUES (:eid, :eval_id, 'ASSIGNEE')
                    RETURNING id
                    """
                ),
                {"eid": ent_mehdi_id, "eval_id": mehdi_u.id},
            ).scalar_one()
        )

        # Autre candidat assigné à `other_eval` (et NON à Mehdi)
        ent_other_id = int(
            conn.execute(
                text(
                    """
                    INSERT INTO entretiens
                        (candidature_id, offre_id, offre_version_id, type, duree_minutes,
                         modalite, lieu_ou_lien, debut, fin, statut, organise_par)
                    VALUES
                        (:cid, :oid, 1, 'technique', 45, 'visio', 'https://meet.doxa.local/2',
                         :debut, :fin, 'CONFIRME', :org)
                    RETURNING id
                    """
                ),
                {
                    "cid": c_other_eval,
                    "oid": offre_m1_id,
                    "debut": now + timedelta(hours=4),
                    "fin": now + timedelta(hours=5),
                    "org": eval_int_u.id,
                },
            ).scalar_one()
        )
        created_entretien_ids.append(ent_other_id)
        conn.execute(
            text(
                """
                INSERT INTO evaluation_assignments (entretien_id, evaluator_id, status)
                VALUES (:eid, :eval_id, 'ASSIGNEE')
                """
            ),
            {"eid": ent_other_id, "eval_id": other_eval_u.id},
        )

        # Ancienne campagne clôturée il y a 6 mois où Mehdi avait encore un statut ASSIGNEE
        ent_closed_id = int(
            conn.execute(
                text(
                    """
                    INSERT INTO entretiens
                        (candidature_id, offre_id, offre_version_id, type, duree_minutes,
                         modalite, lieu_ou_lien, debut, fin, statut, organise_par)
                    VALUES
                        (:cid, :oid, 1, 'technique', 45, 'visio', 'https://meet.doxa.local/old',
                         :debut, :fin, 'REALISE', :org)
                    RETURNING id
                    """
                ),
                {
                    "cid": c_closed,
                    "oid": offre_closed_id,
                    "debut": now - timedelta(days=180),
                    "fin": now - timedelta(days=180) + timedelta(hours=1),
                    "org": eval_int_u.id,
                },
            ).scalar_one()
        )
        created_entretien_ids.append(ent_closed_id)
        assign_closed_id = int(
            conn.execute(
                text(
                    """
                    INSERT INTO evaluation_assignments (entretien_id, evaluator_id, status)
                    VALUES (:eid, :eval_id, 'ASSIGNEE')
                    RETURNING id
                    """
                ),
                {"eid": ent_closed_id, "eval_id": mehdi_u.id},
            ).scalar_one()
        )

        session.commit()

        seed = _SeedContext(
            storage_dir=storage_dir,
            drh=_to_auth_user(drh_u),
            recruteur=_to_auth_user(recruteur_u),
            manager_1=_to_auth_user(m1_u),
            manager_2=_to_auth_user(m2_u),
            eval_interne=_to_auth_user(eval_int_u),
            mehdi=_to_auth_user(mehdi_u),
            other_eval=_to_auth_user(other_eval_u),
            sarah_user=_to_auth_user(sarah_u),
            other_cand_user=_to_auth_user(other_cand_u),
            offre_active_m1=offre_m1_id,
            offre_active_m2=offre_m2_id,
            offre_closed=offre_closed_id,
            cand_active_assigned_mehdi=c_mehdi,
            cand_active_other_eval=c_other_eval,
            cand_active_recue_m1=c_recue,
            cand_active_ecartee_m1=c_ecartee,
            cand_active_en_decision_m1=c_decision,
            cand_active_m2_presel=c_m2_presel,
            cand_closed_campaign=c_closed,
            entretien_mehdi_id=ent_mehdi_id,
            assignment_mehdi_id=assign_mehdi_id,
            entretien_closed_id=ent_closed_id,
            assignment_closed_id=assign_closed_id,
            demande_m1_id=dem_m1_id,
        )

    app.dependency_overrides[get_settings] = lambda: test_settings
    try:
        with TestClient(app) as client:
            yield client, seed
    finally:
        app.dependency_overrides.clear()
        with Session(engine) as cleanup:
            conn = cleanup.connection()
            if created_be08_tables:
                conn.execute(text("DROP TABLE IF EXISTS evaluation_assignments CASCADE"))
                conn.execute(text("DROP TABLE IF EXISTS entretiens CASCADE"))
            elif created_entretien_ids:
                conn.execute(
                    text("DELETE FROM entretiens WHERE id = ANY(:ids)"),
                    {"ids": created_entretien_ids},
                )
            if created_candidature_ids:
                conn.execute(
                    text("DELETE FROM documents WHERE candidature_id = ANY(:ids)"),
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
            if created_offre_ids:
                conn.execute(
                    text("DELETE FROM offres WHERE id = ANY(:ids)"),
                    {"ids": created_offre_ids},
                )
            if created_demande_ids:
                # Les triggers de `fiche_versions` verrouillées empêchent la suppression directe,
                # on neutralise uniquement les lignes de test créées dans cette fixture.
                conn.execute(
                    text("ALTER TABLE fiche_versions DISABLE TRIGGER trg_fiche_versions_immutable")
                )
                conn.execute(
                    text("DELETE FROM demandes WHERE id = ANY(:ids)"),
                    {"ids": created_demande_ids},
                )
                conn.execute(
                    text("ALTER TABLE fiche_versions ENABLE TRIGGER trg_fiche_versions_immutable")
                )
            if created_user_ids:
                conn.execute(
                    text("DELETE FROM users WHERE id = ANY(:ids)"),
                    {"ids": created_user_ids},
                )
            if created_dept_ids:
                conn.execute(
                    text("DELETE FROM departments WHERE id = ANY(:ids)"),
                    {"ids": created_dept_ids},
                )
            cleanup.commit()


def _as_user(app: FastAPI, user: AuthenticatedUser) -> None:
    app.dependency_overrides[get_current_user] = lambda: user


# ---------------------------------------------------------------------------
# 2. Tests SQL schéma : documents, document_chunks (pgvector+tsvector), experience_extraite
# ---------------------------------------------------------------------------


def test_schema_documents_chunks_pgvector_tsvector_and_experience_extraite(
    abac_env: tuple[TestClient, _SeedContext],
) -> None:
    _, seed = abac_env
    engine = get_engine()

    with Session(engine) as session:
        doc = Document(
            candidature_id=seed.cand_active_assigned_mehdi,
            type=DocumentType.CV.value,
            nom_fichier="cv_data.pdf",
            chemin_stockage=generate_storage_key(DocumentMime.PDF),
            mime=DocumentMime.PDF.value,
            taille_octets=len(SAMPLE_PDF_BYTES),
            sha256="a" * 64,
        )
        session.add(doc)
        session.flush()
        assert doc.id is not None

        chunk = DocumentChunk(
            document_id=doc.id,
            offre_id=seed.offre_active_m1,
            candidature_id=seed.cand_active_assigned_mehdi,
            canal_source=CanalSource.PLATEFORME.value,
            section="formations",
            chunk_index=0,
            page_start=1,
            page_end=1,
            contenu="Formation Power BI de 2 jours en distanciel.",
            embedding=[0.01] * EMBEDDING_DIMENSION,
            tsv=text("to_tsvector('french', 'Formation Power BI de 2 jours en distanciel.')"),
        )
        session.add(chunk)
        session.flush()
        assert chunk.id is not None

        exp = ExperienceExtraite(
            document_id=doc.id,
            candidature_id=seed.cand_active_assigned_mehdi,
            chunk_id=chunk.id,
            type=ExperienceType.FORMATION.value,
            organisation="Centre Formation Express",
            poste="Participant",
            secteur="formation",
            outils=["Power BI"],
            duree_mois=0,
        )
        session.add(exp)
        session.commit()

        # Contrainte CHECK DB : taille > 10 Mo rejetée même au niveau SQL
        invalid_doc = Document(
            candidature_id=seed.cand_active_assigned_mehdi,
            type=DocumentType.CV.value,
            nom_fichier="huge.pdf",
            chemin_stockage=generate_storage_key(DocumentMime.PDF),
            mime=DocumentMime.PDF.value,
            taille_octets=MAX_DOCUMENT_SIZE_BYTES + 1,
            sha256="b" * 64,
        )
        session.add(invalid_doc)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


# ---------------------------------------------------------------------------
# 3. Tests REST upload (MIME réel, 10 Mo, UUID privé), listing paginé & streaming
# ---------------------------------------------------------------------------


def test_upload_validation_uuid_storage_list_and_secure_download_headers(
    app: FastAPI,
    abac_env: tuple[TestClient, _SeedContext],
) -> None:
    client, seed = abac_env

    # Sans authentification -> 401
    unauth = client.get(f"/api/candidatures/{seed.cand_active_assigned_mehdi}/documents")
    assert unauth.status_code == 401

    _as_user(app, seed.recruteur)

    # 1. Upload PDF valide avec nom piégé + en-tête MIME volontairement faux -> 201
    resp_pdf = client.post(
        f"/api/candidatures/{seed.cand_active_assigned_mehdi}/documents",
        data={"type": "cv"},
        files={"file": ("../../CV_Sarah_2026.pdf", SAMPLE_PDF_BYTES, "text/plain")},
    )
    assert resp_pdf.status_code == 201, resp_pdf.text
    body_pdf = resp_pdf.json()
    assert body_pdf["mime"] == DocumentMime.PDF.value
    assert body_pdf["type"] == DocumentType.CV.value
    assert body_pdf["nom_fichier"] == "CV_Sarah_2026.pdf"
    assert body_pdf["taille_octets"] == len(SAMPLE_PDF_BYTES)
    assert len(body_pdf["sha256"]) == 64
    assert "chemin_stockage" not in body_pdf

    # Vérifier que le fichier sur disque a un nom UUID hors webroot (jamais le nom d'origine)
    stored_files = list(seed.storage_dir.rglob("*.pdf"))
    assert len(stored_files) == 1
    assert "CV_Sarah" not in stored_files[0].name

    # 2. Upload DOCX valide -> 201
    docx_bytes = _make_valid_docx_bytes()
    resp_docx = client.post(
        f"/api/candidatures/{seed.cand_active_assigned_mehdi}/documents",
        data={"type": "lettre"},
        files={"file": ("lettre.docx", docx_bytes, "application/octet-stream")},
    )
    assert resp_docx.status_code == 201
    assert resp_docx.json()["mime"] == DocumentMime.DOCX.value

    # 3. Fichier HTML déguisé en .pdf avec header application/pdf -> 415
    resp_spoof = client.post(
        f"/api/candidatures/{seed.cand_active_assigned_mehdi}/documents",
        data={"type": "cv"},
        files={
            "file": ("malicious.pdf", b"<html><script>alert(1)</script></html>", "application/pdf")
        },
    )
    assert resp_spoof.status_code == 415
    assert resp_spoof.json()["detail"]["code"] == "UNSUPPORTED_MEDIA_TYPE"

    # 4. Fichier > 10 Mo -> 413
    oversized = SAMPLE_PDF_BYTES + b"0" * MAX_DOCUMENT_SIZE_BYTES
    resp_huge = client.post(
        f"/api/candidatures/{seed.cand_active_assigned_mehdi}/documents",
        data={"type": "cv"},
        files={"file": ("huge.pdf", oversized, "application/pdf")},
    )
    assert resp_huge.status_code == 413
    assert resp_huge.json()["detail"]["code"] == "DOCUMENT_TOO_LARGE"

    # 5. Listing paginé sans fuite de chemin_stockage
    resp_list = client.get(
        f"/api/candidatures/{seed.cand_active_assigned_mehdi}/documents?limit=1&offset=0"
    )
    assert resp_list.status_code == 200
    list_data = resp_list.json()
    assert list_data["total"] == 2
    assert len(list_data["items"]) == 1
    assert "chemin_stockage" not in list_data["items"][0]

    # 6. Streaming sécurisé + en-têtes anti-cache / anti-sniff
    doc_id = body_pdf["id"]
    resp_dl = client.get(f"/api/documents/{doc_id}/download")
    assert resp_dl.status_code == 200
    assert resp_dl.content == SAMPLE_PDF_BYTES
    assert resp_dl.headers["content-type"].startswith("application/pdf")
    assert "attachment;" in resp_dl.headers["content-disposition"]
    assert resp_dl.headers["cache-control"] == "no-store, private"
    assert resp_dl.headers["x-content-type-options"] == "nosniff"


# ---------------------------------------------------------------------------
# 4. TEST SÉCURITÉ MEHDI : fenêtre active 200 -> soumission / annulation / clôture -> 403 + audit
# ---------------------------------------------------------------------------


def test_mehdi_security_active_window_then_auto_revocation_and_audit_log(
    app: FastAPI,
    abac_env: tuple[TestClient, _SeedContext],
) -> None:
    client, seed = abac_env
    engine = get_engine()

    # Le DRH téléverse les CV sur les 3 candidatures clés (assignée Mehdi, autre éval, clôturée).
    _as_user(app, seed.drh)
    doc_mehdi_id = client.post(
        f"/api/candidatures/{seed.cand_active_assigned_mehdi}/documents",
        data={"type": "cv"},
        files={"file": ("cv_candidat_mehdi.pdf", SAMPLE_PDF_BYTES, "application/pdf")},
    ).json()["id"]
    doc_other_eval_id = client.post(
        f"/api/candidatures/{seed.cand_active_other_eval}/documents",
        data={"type": "cv"},
        files={"file": ("cv_autre_evaluateur.pdf", SAMPLE_PDF_BYTES, "application/pdf")},
    ).json()["id"]
    doc_closed_id = client.post(
        f"/api/candidatures/{seed.cand_closed_campaign}/documents",
        data={"type": "cv"},
        files={"file": ("cv_campagne_6_mois.pdf", SAMPLE_PDF_BYTES, "application/pdf")},
    ).json()["id"]

    # Helper vérifiant la présence d'une nouvelle entrée `document.access_denied` dans `audit_logs`.
    def _count_mehdi_denied_audits(doc_id: int) -> int:
        with Session(engine) as s:
            rows = s.exec(
                select(AuditLog).where(
                    col(AuditLog.action) == "document.access_denied",
                    col(AuditLog.actor_id) == seed.mehdi.id,
                    col(AuditLog.entity_type) == "document",
                    col(AuditLog.entity_id) == doc_id,
                )
            ).all()
            return len(rows)

    _as_user(app, seed.mehdi)

    # A. Entretien actif & assignation ASSIGNEE -> 200 OK + présent dans périmètre RAG
    resp_ok = client.get(f"/api/documents/{doc_mehdi_id}/download")
    assert resp_ok.status_code == 200
    assert resp_ok.content == SAMPLE_PDF_BYTES

    with Session(engine) as s:
        assert get_accessible_candidature_ids(s, seed.mehdi) == [seed.cand_active_assigned_mehdi]
        assert check_document_access(s, seed.mehdi, seed.cand_active_assigned_mehdi) is True
        assert check_document_access(s, seed.mehdi, seed.cand_active_other_eval) is False
        assert check_document_access(s, seed.mehdi, seed.cand_closed_campaign) is False

    # B. Assignation passe à EN_COURS -> toujours 200 OK
    with Session(engine) as s:
        s.connection().execute(
            text("UPDATE evaluation_assignments SET status = 'EN_COURS' WHERE id = :id"),
            {"id": seed.assignment_mehdi_id},
        )
        s.commit()
    assert client.get(f"/api/documents/{doc_mehdi_id}/download").status_code == 200

    # C. Candidat NON assigné à Mehdi -> 403 + trace `document.access_denied`
    before_other = _count_mehdi_denied_audits(doc_other_eval_id)
    resp_other = client.get(f"/api/documents/{doc_other_eval_id}/download")
    assert resp_other.status_code == 403
    assert resp_other.json()["detail"]["code"] == "DOCUMENT_ACCESS_DENIED"
    assert _count_mehdi_denied_audits(doc_other_eval_id) == before_other + 1

    # D. Campagne clôturée 6 mois (`CLOTUREE_RETENUE`), même avec assignment='ASSIGNEE' -> 403
    before_closed = _count_mehdi_denied_audits(doc_closed_id)
    resp_closed = client.get(f"/api/documents/{doc_closed_id}/download")
    assert resp_closed.status_code == 403
    assert _count_mehdi_denied_audits(doc_closed_id) == before_closed + 1

    # E. Soumission de la grille (`SOUMISE`) -> RÉVOCATION IMMÉDIATE (403 + audit + RAG vide)
    with Session(engine) as s:
        s.connection().execute(
            text("UPDATE evaluation_assignments SET status = 'SOUMISE' WHERE id = :id"),
            {"id": seed.assignment_mehdi_id},
        )
        s.commit()

    before_sub = _count_mehdi_denied_audits(doc_mehdi_id)
    resp_after_submit = client.get(f"/api/documents/{doc_mehdi_id}/download")
    assert resp_after_submit.status_code == 403
    assert _count_mehdi_denied_audits(doc_mehdi_id) == before_sub + 1

    with Session(engine) as s:
        assert get_accessible_candidature_ids(s, seed.mehdi) == []

    # F. Révocation explicite (`REVOQUEE`) -> 403 + audit
    with Session(engine) as s:
        s.connection().execute(
            text("UPDATE evaluation_assignments SET status = 'REVOQUEE' WHERE id = :id"),
            {"id": seed.assignment_mehdi_id},
        )
        s.commit()
    assert client.get(f"/api/documents/{doc_mehdi_id}/download").status_code == 403
    assert _count_mehdi_denied_audits(doc_mehdi_id) == before_sub + 2

    # G. Entretien annulé (`ANNULE`) même si assignation réouverte -> 403 + audit
    with Session(engine) as s:
        s.connection().execute(
            text("UPDATE evaluation_assignments SET status = 'ASSIGNEE' WHERE id = :id"),
            {"id": seed.assignment_mehdi_id},
        )
        s.connection().execute(
            text("UPDATE entretiens SET statut = 'ANNULE' WHERE id = :id"),
            {"id": seed.entretien_mehdi_id},
        )
        s.commit()
    assert client.get(f"/api/documents/{doc_mehdi_id}/download").status_code == 403
    assert _count_mehdi_denied_audits(doc_mehdi_id) == before_sub + 3

    # H. Clôture de la campagne active (`CLOTUREE_SANS_SUITE`) -> 403 + audit
    with Session(engine) as s:
        s.connection().execute(
            text("UPDATE entretiens SET statut = 'CONFIRME' WHERE id = :id"),
            {"id": seed.entretien_mehdi_id},
        )
        s.connection().execute(
            text("UPDATE offres SET statut = 'CLOTUREE_SANS_SUITE' WHERE id = :id"),
            {"id": seed.offre_active_m1},
        )
        s.commit()
    assert client.get(f"/api/documents/{doc_mehdi_id}/download").status_code == 403
    assert _count_mehdi_denied_audits(doc_mehdi_id) == before_sub + 4

    # I. Demande sous-jacente `REFUSEE` -> 403 + audit
    with Session(engine) as s:
        s.connection().execute(
            text("UPDATE offres SET statut = 'EN_EVALUATION' WHERE id = :id"),
            {"id": seed.offre_active_m1},
        )
        s.connection().execute(
            text("UPDATE demandes SET statut = 'REFUSEE' WHERE id = :id"),
            {"id": seed.demande_m1_id},
        )
        s.commit()
    assert client.get(f"/api/documents/{doc_mehdi_id}/download").status_code == 403
    assert _count_mehdi_denied_audits(doc_mehdi_id) == before_sub + 5

    # J. Pendant ce temps, Samira (DRH) peut toujours auditer la campagne clôturée (200 OK)
    _as_user(app, seed.drh)
    resp_drh = client.get(f"/api/documents/{doc_closed_id}/download")
    assert resp_drh.status_code == 200
    assert resp_drh.content == SAMPLE_PDF_BYTES


# ---------------------------------------------------------------------------
# 5. Matrice ABAC complète tous rôles + contrat partagé RAG (`AgentUserContext`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _FakeAgentUserContext:
    """Reproduit la forme exacte d'`AgentUserContext` (AI-01 / AI-03 : `user_id` + `role` str)."""

    user_id: int
    role: str
    email: str | None = None


def test_abac_matrix_all_roles_and_rag_agent_context_compatibility(
    app: FastAPI,
    abac_env: tuple[TestClient, _SeedContext],
) -> None:
    client, seed = abac_env
    engine = get_engine()

    seeded_all = {
        seed.cand_active_assigned_mehdi,
        seed.cand_active_other_eval,
        seed.cand_active_recue_m1,
        seed.cand_active_ecartee_m1,
        seed.cand_active_en_decision_m1,
        seed.cand_active_m2_presel,
        seed.cand_closed_campaign,
    }

    with Session(engine) as s:
        # 1. DRH : toutes offres (actives + clôturées)
        drh_ids = set(get_accessible_candidature_ids(s, seed.drh)) & seeded_all
        assert drh_ids == seeded_all

        # 2. Recruteur : toutes offres actives uniquement (jamais la campagne clôturée)
        recruteur_ids = set(get_accessible_candidature_ids(s, seed.recruteur)) & seeded_all
        assert recruteur_ids == seeded_all - {seed.cand_closed_campaign}

        # 3. Évaluateur interne : présélectionnées / en évaluation sur offres actives uniquement
        eval_int_ids = set(get_accessible_candidature_ids(s, seed.eval_interne)) & seeded_all
        assert eval_int_ids == {
            seed.cand_active_assigned_mehdi,
            seed.cand_active_other_eval,
            seed.cand_active_m2_presel,
        }

        # 4. Manager 1 : présélectionnées / en évaluation / en décision de SES demandes uniquement
        m1_ids = set(get_accessible_candidature_ids(s, seed.manager_1)) & seeded_all
        assert m1_ids == {
            seed.cand_active_assigned_mehdi,
            seed.cand_active_other_eval,
            seed.cand_active_en_decision_m1,
        }
        assert seed.cand_active_recue_m1 not in m1_ids
        assert seed.cand_active_ecartee_m1 not in m1_ids
        assert seed.cand_active_m2_presel not in m1_ids
        assert seed.cand_closed_campaign not in m1_ids

        # Manager 2 : uniquement ses propres demandes
        m2_ids = set(get_accessible_candidature_ids(s, seed.manager_2)) & seeded_all
        assert m2_ids == {seed.cand_active_m2_presel}

        # 5. Candidat (Sarah) : uniquement ses propres candidatures (multi-candidatures OK)
        sarah_ids = set(get_accessible_candidature_ids(s, seed.sarah_user)) & seeded_all
        assert sarah_ids == {seed.cand_active_assigned_mehdi, seed.cand_active_m2_presel}

        # 6. Évaluateur opérationnel (Mehdi) : uniquement son candidat assigné actif
        mehdi_ids = set(get_accessible_candidature_ids(s, seed.mehdi)) & seeded_all
        assert mehdi_ids == {seed.cand_active_assigned_mehdi}

        # 7. Compatibilité directe avec `AgentUserContext` (AI-03 A4 RAG & A9 Copilote)
        mehdi_agent_ctx = _FakeAgentUserContext(user_id=seed.mehdi.id, role="evaluateur")
        assert get_accessible_candidature_ids(s, mehdi_agent_ctx) == [
            seed.cand_active_assigned_mehdi
        ]
        m1_agent_ctx = _FakeAgentUserContext(user_id=seed.manager_1.id, role="manager")
        assert set(get_accessible_candidature_ids(s, m1_agent_ctx)) & seeded_all == m1_ids

        # 8. Compte inactif -> fail-closed
        inactive_user = seed.drh.model_copy(update={"actif": False})
        assert get_accessible_candidature_ids(s, inactive_user) == []
        assert check_document_access(s, inactive_user, seed.cand_active_assigned_mehdi) is False

    # 9. Vérification HTTP candidat : Sarah peut téléverser/télécharger son CV, pas celui d'un autre
    _as_user(app, seed.sarah_user)
    up_own = client.post(
        f"/api/candidatures/{seed.cand_active_assigned_mehdi}/documents",
        data={"type": "cv"},
        files={"file": ("mon_cv.pdf", SAMPLE_PDF_BYTES, "application/pdf")},
    )
    assert up_own.status_code == 201
    own_doc_id = up_own.json()["id"]
    assert client.get(f"/api/documents/{own_doc_id}/download").status_code == 200

    # Sarah tente de déposer une pièce sur la candidature de Youssef -> 403
    up_other = client.post(
        f"/api/candidatures/{seed.cand_active_other_eval}/documents",
        data={"type": "cv"},
        files={"file": ("intrus.pdf", SAMPLE_PDF_BYTES, "application/pdf")},
    )
    assert up_other.status_code == 403

    # Youssef tente de télécharger le CV de Sarah -> 403
    _as_user(app, seed.other_cand_user)
    assert client.get(f"/api/documents/{own_doc_id}/download").status_code == 403

    # Mehdi (évaluateur) ne peut pas téléverser de pièce (lecture seule) -> 403
    _as_user(app, seed.mehdi)
    up_eval = client.post(
        f"/api/candidatures/{seed.cand_active_assigned_mehdi}/documents",
        data={"type": "autre"},
        files={"file": ("note.pdf", SAMPLE_PDF_BYTES, "application/pdf")},
    )
    assert up_eval.status_code == 403


def test_evaluateur_fails_closed_when_be08_tables_are_absent() -> None:
    """Sans tables BE-08 en base, l'évaluateur échoue fermé (`[]`) sans erreur SQL."""
    engine = get_engine()
    mehdi_ctx = _FakeAgentUserContext(user_id=999999, role="evaluateur")
    with Session(engine) as session:
        assert get_accessible_candidature_ids(session, mehdi_ctx) == []
        assert check_document_access(session, mehdi_ctx, 1) is False
