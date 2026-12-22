"""Script de seed idempotent calqué sur les personas et scénarios de l'Annexe Doxa (BE-10 / #11).

Exécution CLI :
    cd apps/api
    uv run python -m recrutement_api.seed_demo
    uv run python -m recrutement_api.seed_demo --with-rag-index
    uv run python -m recrutement_api.seed_demo --regenerate-pdfs --with-rag-index

Garanties d'ingénierie :
- 100 % idempotent : relançable autant de fois que nécessaire sans créer de doublons
  (ni en base PostgreSQL, ni sur le disque privé `DOCUMENT_STORAGE_DIR`, ni dans `audit_logs`).
- Mots de passe de démo hachés en argon2id (jamais de secret de production en dur).
- Respecte les triggers d'immuabilité PostgreSQL (`fiche_versions`, `demande_criteria`,
  `offre_versions`, `audit_logs`).
- Compatibilité directe avec l'architecture agentique (`architecture-agentique.md`) et
  délégation automatique vers `AI-02` (`index_all_pending_documents`) lorsqu'il est installé
  et configuré, avec repli déterministe intégré (`pypdf` + `pgvector` + `tsvector`).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import logging
import math
import os
import re
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func
from sqlmodel import Session, col, select

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.db import get_engine
from recrutement_api.core.security import hash_password
from recrutement_api.demo_cvs import (
    DEFAULT_DEMO_CVS_DIR,
    DEMO_CV_SPECS,
    DEMO_CV_SPECS_BY_FILENAME,
    DemoCvSpec,
    build_cv_pdf_bytes,
    extract_pdf_text,
    generate_all_demo_cvs,
)
from recrutement_api.modules.audit import AuditActor, record_audit_event
from recrutement_api.modules.audit.models import AuditLog
from recrutement_api.modules.auth.models import User, UserRole
from recrutement_api.modules.candidatures.models import (
    CanalSource,
    Candidat,
    Candidature,
    CandidatureTransition,
    Motif,
    MotifApplicableA,
    StatutCandidature,
)
from recrutement_api.modules.decisions.models import (
    Decision,
    DecisionMode,
    DecisionOpinion,
    DecisionStatus,
    OpinionRole,
    OpinionType,
    Synthese,
)
from recrutement_api.modules.demandes.models import (
    CritereCategorie,
    Demande,
    DemandeCause,
    DemandeCritere,
    DemandePrecision,
    DemandeStatus,
    FicheVersion,
    ModeVerification,
)
from recrutement_api.modules.documents.models import (
    EMBEDDING_DIMENSION,
    Document,
    DocumentChunk,
    DocumentMime,
    DocumentType,
    ExperienceExtraite,
)
from recrutement_api.modules.documents.storage import (
    compute_sha256,
    generate_storage_key,
    resolve_storage_path,
    write_document_bytes,
)
from recrutement_api.modules.entretiens.models import (
    AvailabilitySlot,
    CandidateSlotToken,
    Entretien,
    EvaluationAssignment,
    EvaluationAssignmentStatus,
    ModaliteEntretien,
    ProposedSlot,
    StatutEntretien,
    StatutProposedSlot,
    TypeEntretien,
)
from recrutement_api.modules.evaluations.models import (
    Evaluation,
    EvaluationNote,
    RecommandationEvaluation,
    StatutEvaluation,
)
from recrutement_api.modules.notifications.models import (
    Notification,
    NotificationCanal,
    NotificationEventType,
    NotificationStatus,
)
from recrutement_api.modules.offres.models import (
    Cabinet,
    CanalDiffusion,
    DiffusionStrategy,
    Offre,
    OffreStatus,
    OffreVersion,
    StrategieStatus,
    TypePieceRequise,
)
from recrutement_api.modules.organisation.models import (
    Competence,
    CriteriaCatalog,
    CriteriaCategory,
    Department,
    UserCompetence,
)

logger = logging.getLogger(__name__)

# Mot de passe local de démonstration uniquement (configurable via DEMO_SEED_PASSWORD).
# Jamais utilisé en production (`APP_ENV=production` refuse d'exécuter le seed démo).
DEFAULT_DEMO_PASSWORD = os.getenv("DEMO_SEED_PASSWORD", "DoxaDemo2026!")

# Dates ancre déterministes garantissant une idempotence absolue entre lancements.
DEMO_TUESDAY = date(2026, 12, 22)
DEMO_WEDNESDAY = date(2026, 12, 23)
DEMO_THURSDAY = date(2026, 12, 24)
HISTORICAL_CAMPAIGN_DT = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)

# Intitulés canoniques servant de clés métier stables pour l'idempotence.
TITLE_OFFRE_1_COMMERCIAL = "Chargé de Clientèle B2B (Oran x2 / Tlemcen x1)"
TITLE_OFFRE_2_DATA = "Analyste de Données — Risque & Pilotage BI"
TITLE_OFFRE_3_MARKETING = "Chargé(e) de Marketing Digital"
TITLE_OFFRE_4_COMMUNICATION = "Chargé(e) de Communication Interne & Corporate"
TITLE_OFFRE_5_HISTORIQUE = "Ingénieur Data Senior — Campagne S1 (Clôturée)"

_SECTION_HEADING_MAP: dict[str, str] = {
    "PROFIL": "resume",
    "EXPERIENCE PROFESSIONNELLE": "experiences",
    "PROJETS PROFESSIONNELS": "projets",
    "FORMATIONS ET CERTIFICATIONS": "formations",
    "COMPETENCES TECHNIQUES": "competences",
    "LANGUES": "langues",
    "NOTES COMPLEMENTAIRES": "autre",
}
_WORD_RE = re.compile(r"[a-zA-Z0-9À-ÿ]{2,}")


@dataclass(frozen=True, slots=True)
class SeedDemoSummary:
    """Identifiants créés ou réutilisés par `seed_demo` (utile pour les tests E2E et le CLI)."""

    users: dict[str, int]
    departments: dict[str, int]
    competences: dict[str, int]
    demandes: dict[str, int]
    fiche_versions: dict[str, int]
    offres: dict[str, int]
    candidatures: dict[str, int]
    documents: dict[str, int]
    entretiens: dict[str, int]
    sarah_slot_token: str | None
    rag_indexed_documents: int
    rag_chunks_count: int
    rag_experiences_count: int


def _require_id(entity_id: int | None, label: str) -> int:
    if entity_id is None:
        raise RuntimeError(f"Identifiant manquant après persistance de '{label}'.")
    return int(entity_id)


def _utc_dt(target_date: date, hour: int, minute: int = 0) -> datetime:
    return datetime(target_date.year, target_date.month, target_date.day, hour, minute, tzinfo=UTC)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 1. Socle organisationnel, comptes personas & référentiels
# ---------------------------------------------------------------------------


def _ensure_department(
    session: Session,
    *,
    nom: str,
    criteres_defaut: list[dict[str, Any]],
    langues_defaut: list[str],
) -> Department:
    existing = session.exec(select(Department).where(Department.nom == nom)).first()
    if existing is not None:
        return existing
    dept = Department(
        nom=nom,
        criteres_defaut=criteres_defaut,
        langues_defaut=langues_defaut,
    )
    session.add(dept)
    session.flush()
    return dept


def _ensure_criteria_catalog(
    session: Session,
    *,
    department_id: int,
    libelle: str,
    categorie_defaut: CriteriaCategory,
    description: str,
) -> None:
    existing = session.exec(
        select(CriteriaCatalog).where(
            CriteriaCatalog.department_id == department_id,
            CriteriaCatalog.libelle == libelle,
        )
    ).first()
    if existing is not None:
        return
    session.add(
        CriteriaCatalog(
            department_id=department_id,
            libelle=libelle,
            categorie_defaut=categorie_defaut.value,
            description=description,
        )
    )
    session.flush()


def _ensure_competence(session: Session, *, libelle: str, categorie: str) -> Competence:
    existing = session.exec(select(Competence).where(Competence.libelle == libelle)).first()
    if existing is not None:
        return existing
    comp = Competence(libelle=libelle, categorie=categorie)
    session.add(comp)
    session.flush()
    return comp


def _ensure_user(
    session: Session,
    *,
    email: str,
    prenom: str,
    nom: str,
    role: UserRole,
    department_id: int | None,
    password_hash: str,
) -> User:
    normalized = email.strip().lower()
    existing = session.exec(select(User).where(User.email == normalized)).first()
    if existing is not None:
        return existing
    user = User(
        email=normalized,
        prenom=prenom,
        nom=nom,
        role=role.value,
        department_id=department_id,
        password_hash=password_hash,
        actif=True,
    )
    session.add(user)
    session.flush()
    return user


def _ensure_user_competence(
    session: Session,
    *,
    user_id: int,
    competence_id: int,
    niveau: int,
) -> None:
    existing = session.exec(
        select(UserCompetence).where(
            UserCompetence.user_id == user_id,
            UserCompetence.competence_id == competence_id,
        )
    ).first()
    if existing is not None:
        return
    session.add(UserCompetence(user_id=user_id, competence_id=competence_id, niveau=niveau))
    session.flush()


def _ensure_cabinet(
    session: Session,
    *,
    nom: str,
    wilaya: str,
    specialites: list[str],
    contact_email: str,
    missions_realisees: int,
    taux_reussite: Decimal,
) -> Cabinet:
    existing = session.exec(select(Cabinet).where(Cabinet.nom == nom)).first()
    if existing is not None:
        return existing
    cab = Cabinet(
        nom=nom,
        wilaya=wilaya,
        specialites=specialites,
        contact_email=contact_email,
        missions_realisees=missions_realisees,
        taux_reussite=taux_reussite,
    )
    session.add(cab)
    session.flush()
    return cab


def _ensure_motif(
    session: Session,
    *,
    code: str,
    libelle: str,
    applicable_a: MotifApplicableA,
) -> Motif:
    existing = session.exec(select(Motif).where(Motif.code == code)).first()
    if existing is not None:
        return existing
    motif = Motif(code=code, libelle=libelle, applicable_a=applicable_a.value)
    session.add(motif)
    session.flush()
    return motif


def _ensure_availability(
    session: Session,
    *,
    user_id: int,
    debut: datetime,
    fin: datetime,
    disponible: bool = True,
) -> None:
    existing = session.exec(
        select(AvailabilitySlot).where(
            AvailabilitySlot.user_id == user_id,
            AvailabilitySlot.debut == debut,
            AvailabilitySlot.fin == fin,
        )
    ).first()
    if existing is not None:
        return
    session.add(
        AvailabilitySlot(
            user_id=user_id,
            debut=debut,
            fin=fin,
            disponible=disponible,
        )
    )
    session.flush()


def _ensure_audit_event(
    session: Session,
    *,
    action: str,
    entity_type: str,
    entity_id: int,
    actor: AuditActor,
    old_status: str | None = None,
    new_status: str | None = None,
    decision_mode: str | None = None,
    motif: str | None = None,
    demande_id: int | None = None,
    offre_id: int | None = None,
    fiche_version_id: int | None = None,
    via_ia: bool = False,
    metadata: dict[str, Any] | None = None,
    created_at: datetime | None = None,
) -> None:
    """Enregistre un événement d'audit une seule fois (idempotent sur table append-only)."""
    conditions: list[Any] = [
        AuditLog.action == action,
        AuditLog.entity_type == entity_type,
        AuditLog.entity_id == entity_id,
    ]
    if demande_id is not None:
        conditions.append(AuditLog.demande_id == demande_id)
    if offre_id is not None:
        conditions.append(AuditLog.offre_id == offre_id)
    if new_status is not None:
        conditions.append(AuditLog.new_status == new_status)
    if fiche_version_id is not None:
        conditions.append(AuditLog.fiche_version_id == fiche_version_id)

    existing = session.exec(select(AuditLog.id).where(*conditions)).first()
    if existing is not None:
        return

    if created_at is not None:
        session.add(
            AuditLog(
                demande_id=demande_id,
                offre_id=offre_id,
                entity_type=entity_type,
                entity_id=entity_id,
                action=action,
                actor_id=actor.user_id,
                actor_role=actor.role,
                old_status=old_status,
                new_status=new_status,
                decision_mode=decision_mode,
                motif=motif,
                fiche_version_id=fiche_version_id,
                via_ia=via_ia,
                metadata_json=dict(metadata) if metadata else {},
                created_at=created_at,
            )
        )
        session.flush()
        return

    record_audit_event(
        session,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor=actor,
        old_status=old_status,
        new_status=new_status,
        decision_mode=decision_mode,
        motif=motif,
        demande_id=demande_id,
        offre_id=offre_id,
        fiche_version_id=fiche_version_id,
        via_ia=via_ia,
        metadata=metadata,
    )


def _find_demande_by_title(session: Session, intitule: str) -> tuple[Demande, FicheVersion] | None:
    return session.exec(
        select(Demande, FicheVersion)
        .join(FicheVersion, col(FicheVersion.demande_id) == col(Demande.id))
        .where(FicheVersion.intitule == intitule)
        .order_by(col(FicheVersion.numero).asc())
    ).first()


def _ensure_candidat_and_candidature(
    session: Session,
    *,
    email: str,
    prenom: str,
    nom: str,
    telephone: str | None,
    user_id: int | None,
    offre_id: int,
    canal_source: CanalSource,
    statut: StatutCandidature,
    score_indispensables: Decimal | None,
    score_formables: Decimal | None,
    score_total: Decimal | None,
    recue_le: datetime,
) -> tuple[Candidat, Candidature]:
    normalized = email.strip().lower()
    candidat = session.exec(select(Candidat).where(Candidat.email == normalized)).first()
    if candidat is None:
        candidat = Candidat(
            user_id=user_id,
            email=normalized,
            nom=nom,
            prenom=prenom,
            telephone=telephone,
            created_at=recue_le,
        )
        session.add(candidat)
        session.flush()
    elif user_id is not None and candidat.user_id is None:
        candidat.user_id = user_id
        session.add(candidat)
        session.flush()

    candidat_id = _require_id(candidat.id, "candidat")
    candidature = session.exec(
        select(Candidature).where(
            Candidature.candidat_id == candidat_id,
            Candidature.offre_id == offre_id,
        )
    ).first()
    if candidature is None:
        candidature = Candidature(
            candidat_id=candidat_id,
            offre_id=offre_id,
            canal_source=canal_source.value,
            statut=statut.value,
            pieces_manquantes=[],
            score_indispensables=score_indispensables,
            score_formables=score_formables,
            score_total=score_total,
            recue_le=recue_le,
        )
        session.add(candidature)
        session.flush()
    return candidat, candidature


def _ensure_transition(
    session: Session,
    *,
    candidature_id: int,
    de: str | None,
    vers: str,
    actor_id: int | None,
    motif_id: int | None = None,
    commentaire: str | None = None,
    created_at: datetime | None = None,
) -> None:
    existing = session.exec(
        select(CandidatureTransition.id).where(
            CandidatureTransition.candidature_id == candidature_id,
            CandidatureTransition.de == de,
            CandidatureTransition.vers == vers,
        )
    ).first()
    if existing is not None:
        return
    session.add(
        CandidatureTransition(
            candidature_id=candidature_id,
            de=de,
            vers=vers,
            motif_id=motif_id,
            commentaire=commentaire,
            actor_id=actor_id,
            via_ia=False,
            created_at=created_at or datetime.now(UTC),
        )
    )
    session.flush()


def _ensure_cv_document(
    session: Session,
    *,
    candidature_id: int,
    spec: DemoCvSpec,
    pdf_dir: Path,
    storage_root: Path,
    created_at: datetime | None = None,
) -> Document:
    """Stocke le CV PDF dans `DOCUMENT_STORAGE_DIR` (nom UUID privé) et l'enregistre en base."""
    pdf_path = pdf_dir / spec.filename
    if pdf_path.is_file():
        pdf_bytes = pdf_path.read_bytes()
    else:
        pdf_bytes = build_cv_pdf_bytes(spec)
        pdf_dir.mkdir(parents=True, exist_ok=True)
        pdf_path.write_bytes(pdf_bytes)

    existing = session.exec(
        select(Document).where(
            Document.candidature_id == candidature_id,
            Document.type == DocumentType.CV.value,
            Document.nom_fichier == spec.filename,
        )
    ).first()
    if existing is not None:
        # Si le répertoire var/documents a été purgé, restaure le fichier physique de façon sûre.
        disk_path = resolve_storage_path(storage_root, existing.chemin_stockage)
        if not disk_path.is_file():
            write_document_bytes(storage_root, existing.chemin_stockage, pdf_bytes)
        return existing

    storage_key = generate_storage_key(DocumentMime.PDF)
    write_document_bytes(storage_root, storage_key, pdf_bytes)
    doc = Document(
        candidature_id=candidature_id,
        type=DocumentType.CV.value,
        nom_fichier=spec.filename,
        chemin_stockage=storage_key,
        mime=DocumentMime.PDF.value,
        taille_octets=len(pdf_bytes),
        sha256=compute_sha256(pdf_bytes),
        created_at=created_at or datetime.now(UTC),
    )
    session.add(doc)
    session.flush()
    return doc


# ---------------------------------------------------------------------------
# 2. Indexation RAG optionnelle (`--with-rag-index`)
# ---------------------------------------------------------------------------


def _deterministic_hash_embedding(text_value: str) -> list[float]:
    """Génère un vecteur unitaire déterministe de dimension 1536 (repli local sans clé LLM)."""
    vector = [0.0] * EMBEDDING_DIMENSION
    tokens = _WORD_RE.findall(text_value.lower())
    if not tokens:
        vector[0] = 1.0
        return vector

    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % EMBEDDING_DIMENSION
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vector[idx] += sign

    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        vector[0] = 1.0
        return vector
    return [round(v / norm, 6) for v in vector]


def _split_cv_into_canonical_sections(full_text: str) -> list[tuple[str, str]]:
    """Découpe le texte extrait par `pypdf` selon les titres de sections canoniques du CV."""
    sections: list[tuple[str, list[str]]] = []
    current_section = "resume"
    current_lines: list[str] = []

    for raw_line in full_text.splitlines():
        cleaned = raw_line.strip()
        if not cleaned:
            continue
        upper = cleaned.upper()
        if upper in _SECTION_HEADING_MAP:
            if current_lines:
                sections.append((current_section, current_lines))
            current_section = _SECTION_HEADING_MAP[upper]
            current_lines = []
        else:
            current_lines.append(cleaned)

    if current_lines:
        sections.append((current_section, current_lines))

    return [(sec, "\n".join(lines).strip()) for sec, lines in sections if lines]


def _try_ai02_rag_indexing(session: Session, storage_root: Path) -> tuple[int, int, int] | None:
    """Délègue à `AI-02` (`index_all_pending_documents`) s'il est présent et configuré."""
    try:
        ingestion_mod = importlib.import_module("recrutement_api.modules.assistant.rag.ingestion")
    except ModuleNotFoundError:
        return None

    index_fn = getattr(ingestion_mod, "index_all_pending_documents", None)
    if index_fn is None:
        return None

    try:
        batch_result = index_fn(session, base_storage_dir=storage_root)
    except Exception as exc:
        logger.info(
            "Pipeline AI-02 indisponible ou non configuré (%s) — repli déterministe.",
            type(exc).__name__,
        )
        session.rollback()
        return None

    indexed = list(getattr(batch_result, "indexed", ()))
    chunks = sum(int(getattr(item, "chunks_count", 0)) for item in indexed)
    exps = sum(int(getattr(item, "experiences_count", 0)) for item in indexed)
    return len(indexed), chunks, exps


def _run_deterministic_rag_indexing(
    session: Session,
    *,
    storage_root: Path,
) -> tuple[int, int, int]:
    """Peuple `document_chunks` (`pgvector` + `tsvector`) et `experience_extraite` sans clé LLM."""
    rows = session.exec(
        select(Document, Candidature)
        .join(Candidature, col(Candidature.id) == col(Document.candidature_id))
        .where(col(Document.indexe_le).is_(None))
        .order_by(col(Document.id).asc())
    ).all()

    indexed_docs = 0
    total_chunks = 0
    total_experiences = 0

    for doc, candidature in rows:
        doc_id = _require_id(doc.id, "documents")
        cand_id = _require_id(candidature.id, "candidatures")
        file_path = resolve_storage_path(storage_root, doc.chemin_stockage)
        if not file_path.is_file():
            continue

        full_text = extract_pdf_text(file_path)
        sections = _split_cv_into_canonical_sections(full_text)
        if not sections:
            sections = [("autre", full_text)]

        # Ré-indexation idempotente du document courant.
        session.execute(
            delete(ExperienceExtraite).where(col(ExperienceExtraite.document_id) == doc_id)
        )
        session.execute(delete(DocumentChunk).where(col(DocumentChunk.document_id) == doc_id))

        section_first_chunk_id: dict[str, int] = {}
        for idx, (section_name, content) in enumerate(sections):
            chunk = DocumentChunk(
                document_id=doc_id,
                offre_id=candidature.offre_id,
                candidature_id=cand_id,
                canal_source=candidature.canal_source,
                section=section_name,
                chunk_index=idx,
                page_start=1,
                page_end=1,
                contenu=content,
                embedding=_deterministic_hash_embedding(content),
                tsv=func.to_tsvector("french", content),
            )
            session.add(chunk)
            session.flush()
            chunk_id = _require_id(chunk.id, "document_chunks")
            section_first_chunk_id.setdefault(section_name, chunk_id)
            total_chunks += 1

        spec = DEMO_CV_SPECS_BY_FILENAME.get(doc.nom_fichier)
        if spec is not None:
            for exp_seed in spec.structured_experiences:
                target_section = "formations" if exp_seed.type == "formation" else "experiences"
                chunk_ref = section_first_chunk_id.get(target_section)
                session.add(
                    ExperienceExtraite(
                        document_id=doc_id,
                        candidature_id=cand_id,
                        chunk_id=chunk_ref,
                        type=exp_seed.type,
                        organisation=exp_seed.organisation,
                        poste=exp_seed.poste,
                        secteur=exp_seed.secteur,
                        outils=list(exp_seed.outils),
                        debut=exp_seed.debut,
                        fin=exp_seed.fin,
                        duree_mois=exp_seed.duree_mois,
                        en_cours=exp_seed.en_cours,
                        extrait_source=exp_seed.extrait_source,
                    )
                )
                total_experiences += 1

        doc.texte_extrait = full_text
        doc.indexe_le = datetime.now(UTC)
        session.add(doc)
        indexed_docs += 1

    session.commit()
    return indexed_docs, total_chunks, total_experiences


# ---------------------------------------------------------------------------
# 3. Orchestration complète du seed Annexe
# ---------------------------------------------------------------------------


def seed_demo(
    session: Session,
    *,
    settings: Settings | None = None,
    pdf_dir: Path = DEFAULT_DEMO_CVS_DIR,
    with_rag_index: bool = False,
    regenerate_pdfs: bool = False,
    demo_password: str | None = None,
) -> SeedDemoSummary:
    """Peuple de façon 100 % idempotente tout le jeu de démonstration de l'Annexe Doxa."""
    cfg = settings or get_settings()
    if cfg.is_production:
        raise RuntimeError(
            "Le script `seed_demo.py` est strictement interdit lorsque `APP_ENV=production`."
        )

    storage_root = cfg.document_storage_path
    generate_all_demo_cvs(pdf_dir, force=regenerate_pdfs)

    # -----------------------------------------------------------------------
    # 1. Départements, catalogue de critères, compétences, cabinets & motifs
    # -----------------------------------------------------------------------
    dept_commercial = _ensure_department(
        session,
        nom="Commercial",
        criteres_defaut=[
            {"libelle": "Maîtrise FR/EN", "categorie": "INDISPENSABLE"},
            {"libelle": "Expérience commerciale", "categorie": "FORMABLE"},
            {"libelle": "Outils CRM", "categorie": "FORMABLE"},
        ],
        langues_defaut=["Français", "Anglais", "Arabe"],
    )
    dept_tech = _ensure_department(
        session,
        nom="Tech & Data",
        criteres_defaut=[
            {"libelle": "Analyse de données & SQL", "categorie": "INDISPENSABLE"},
            {"libelle": "Power BI en production", "categorie": "INDISPENSABLE"},
            {"libelle": "Expérience secteur bancaire", "categorie": "INDISPENSABLE"},
            {"libelle": "Python & automatisation reporting", "categorie": "FORMABLE"},
        ],
        langues_defaut=["Français", "Anglais"],
    )
    dept_mkt = _ensure_department(
        session,
        nom="Marketing & Communication",
        criteres_defaut=[
            {"libelle": "Stratégie Marketing Digital", "categorie": "INDISPENSABLE"},
            {"libelle": "Communication éditoriale & presse", "categorie": "INDISPENSABLE"},
            {"libelle": "Outils Analytics & SEO/SEA", "categorie": "FORMABLE"},
        ],
        langues_defaut=["Français", "Anglais", "Arabe"],
    )
    dept_rh = _ensure_department(
        session,
        nom="Ressources Humaines",
        criteres_defaut=[
            {"libelle": "Conduite d'entretien structuré", "categorie": "INDISPENSABLE"},
            {"libelle": "Droit social algérien", "categorie": "INDISPENSABLE"},
        ],
        langues_defaut=["Français", "Arabe"],
    )

    dept_comm_id = _require_id(dept_commercial.id, "departments.Commercial")
    dept_tech_id = _require_id(dept_tech.id, "departments.Tech & Data")
    dept_mkt_id = _require_id(dept_mkt.id, "departments.Marketing & Communication")
    dept_rh_id = _require_id(dept_rh.id, "departments.Ressources Humaines")

    catalog_items = (
        (
            dept_comm_id,
            "Maîtrise FR/EN",
            CriteriaCategory.INDISPENSABLE,
            "Capacité à conduire un rendez-vous client B2B en français et anglais.",
        ),
        (
            dept_comm_id,
            "Expérience commerciale",
            CriteriaCategory.FORMABLE,
            "Expérience terrain B2B ou fort potentiel commercial formable en interne.",
        ),
        (
            dept_comm_id,
            "Outils CRM",
            CriteriaCategory.FORMABLE,
            "Prise en main du CRM interne Doxa (formation prévue à l'intégration).",
        ),
        (
            dept_tech_id,
            "Analyse de données & SQL",
            CriteriaCategory.INDISPENSABLE,
            "Requêtes SQL complexes, modélisation dimensionnelle et fiabilité des indicateurs.",
        ),
        (
            dept_tech_id,
            "Power BI en production",
            CriteriaCategory.INDISPENSABLE,
            "Déploiement réel de tableaux de bord DAX/Power Query (hors initiation courte).",
        ),
        (
            dept_tech_id,
            "Expérience secteur bancaire",
            CriteriaCategory.INDISPENSABLE,
            "Projets data sur risque crédit, monétique, trésorerie ou reporting prudentiel.",
        ),
        (
            dept_tech_id,
            "Python & automatisation reporting",
            CriteriaCategory.FORMABLE,
            "Scripts pandas/ETL automatisant la préparation des jeux de données.",
        ),
        (
            dept_mkt_id,
            "Stratégie Marketing Digital",
            CriteriaCategory.INDISPENSABLE,
            "Pilotage campagnes acquisition multicanal et mesure du ROI.",
        ),
        (
            dept_mkt_id,
            "Communication éditoriale & presse",
            CriteriaCategory.INDISPENSABLE,
            "Rédaction institutionnelle, communication interne et gestion de crise.",
        ),
    )
    for d_id, lib, cat, desc in catalog_items:
        _ensure_criteria_catalog(
            session,
            department_id=d_id,
            libelle=lib,
            categorie_defaut=cat,
            description=desc,
        )

    comp_sql = _ensure_competence(session, libelle="Analyse de données & SQL", categorie="data")
    comp_pbi = _ensure_competence(session, libelle="Power BI", categorie="data")
    comp_banque = _ensure_competence(session, libelle="Secteur Bancaire", categorie="metier")
    comp_python = _ensure_competence(session, libelle="Python Data", categorie="data")
    comp_mkt = _ensure_competence(session, libelle="Marketing Digital", categorie="marketing")
    comp_comm = _ensure_competence(
        session, libelle="Communication Corporate", categorie="communication"
    )
    comp_crm = _ensure_competence(session, libelle="Relation Client & CRM", categorie="commercial")

    # Motifs de référence (RG-15 : motif obligatoire sur ECARTEE / REFUS / NON_RETENU).
    motif_hors_sujet = _ensure_motif(
        session,
        code="HORS_SUJET",
        libelle="Profil hors périmètre métier par rapport aux critères indispensables",
        applicable_a=MotifApplicableA.ECART,
    )
    _ensure_motif(
        session,
        code="FORMATION_COURTE_SANS_PROJET",
        libelle="Formation courte uniquement (ex. 2 jours) sans mise en production réelle",
        applicable_a=MotifApplicableA.ECART,
    )
    _ensure_motif(
        session,
        code="CRITERE_INDISPENSABLE_MANQUANT",
        libelle="Critère indispensable non satisfait (secteur ou compétence clé)",
        applicable_a=MotifApplicableA.ECART,
    )
    _ensure_motif(
        session,
        code="BUDGET_GELE",
        libelle="Gel budgétaire ou arbitrage direction",
        applicable_a=MotifApplicableA.REFUS_DEMANDE,
    )
    _ensure_motif(
        session,
        code="CANDIDAT_PLUS_ALIGNE",
        libelle="Autre candidature mieux alignée sur la grille pondérée",
        applicable_a=MotifApplicableA.NON_RETENU,
    )

    # Cabinets spécialisés (Étape 4 & Agent A3).
    cabinet_data = _ensure_cabinet(
        session,
        nom="Maghreb Tech Search",
        wilaya="Alger",
        specialites=["Data", "BI", "Banque", "IA"],
        contact_email="contact@maghreb-tech-search.dz",
        missions_realisees=14,
        taux_reussite=Decimal("85.71"),
    )
    _ensure_cabinet(
        session,
        nom="Oran Commercial Talent",
        wilaya="Oran",
        specialites=["Commercial", "B2B", "Relation Client"],
        contact_email="recrutement@oran-talent.dz",
        missions_realisees=19,
        taux_reussite=Decimal("89.47"),
    )
    _ensure_cabinet(
        session,
        nom="Atlas Executive Recruitment",
        wilaya="Alger",
        specialites=["Finance", "Banque", "Direction", "Data"],
        contact_email="exec@atlas-recruitment.dz",
        missions_realisees=11,
        taux_reussite=Decimal("81.82"),
    )

    # -----------------------------------------------------------------------
    # 2. Les 6 personas de l'Annexe + évaluateurs/managers complémentaires
    # -----------------------------------------------------------------------
    raw_password = demo_password if demo_password is not None else DEFAULT_DEMO_PASSWORD
    # Un seul calcul argon2id par exécution (coût maîtrisé tout en restant 100% réaliste).
    shared_password_hash = hash_password(raw_password)

    user_nassim = _ensure_user(
        session,
        email="nassim@doxa.dz",
        prenom="Nassim",
        nom="Manager",
        role=UserRole.MANAGER,
        department_id=dept_comm_id,
        password_hash=shared_password_hash,
    )
    user_samira = _ensure_user(
        session,
        email="samira@doxa.dz",
        prenom="Samira",
        nom="DRH",
        role=UserRole.DRH,
        department_id=dept_rh_id,
        password_hash=shared_password_hash,
    )
    user_ines = _ensure_user(
        session,
        email="ines@doxa.dz",
        prenom="Inès",
        nom="Recruteuse",
        role=UserRole.RECRUTEUR,
        department_id=dept_rh_id,
        password_hash=shared_password_hash,
    )
    # Email aligné sur `auth/demo_personas.py` (`eval.interne@doxa.dz`) + prénom Karim (issue #11).
    user_karim = _ensure_user(
        session,
        email="eval.interne@doxa.dz",
        prenom="Karim",
        nom="Bensaid",
        role=UserRole.EVALUATEUR_INTERNE,
        department_id=dept_rh_id,
        password_hash=shared_password_hash,
    )
    user_mehdi = _ensure_user(
        session,
        email="mehdi@doxa.dz",
        prenom="Mehdi",
        nom="Khelil",
        role=UserRole.EVALUATEUR,
        department_id=dept_tech_id,
        password_hash=shared_password_hash,
    )
    user_sarah = _ensure_user(
        session,
        email="sarah@example.com",
        prenom="Sarah",
        nom="Benmansour",
        role=UserRole.CANDIDAT,
        department_id=None,
        password_hash=shared_password_hash,
    )
    # Évaluateurs Data alternatifs (scénario désistement de Mehdi / Agent A7).
    user_yasmine = _ensure_user(
        session,
        email="yasmine@doxa.dz",
        prenom="Yasmine",
        nom="Boudjemaa",
        role=UserRole.EVALUATEUR,
        department_id=dept_tech_id,
        password_hash=shared_password_hash,
    )
    user_amine = _ensure_user(
        session,
        email="amine@doxa.dz",
        prenom="Amine",
        nom="Cherfaoui",
        role=UserRole.EVALUATEUR,
        department_id=dept_tech_id,
        password_hash=shared_password_hash,
    )
    # Évaluatrice Marketing & Communication (entretiens de Sarah) + Managers Tech & Marketing.
    user_nadia = _ensure_user(
        session,
        email="nadia@doxa.dz",
        prenom="Nadia",
        nom="Messaoudi",
        role=UserRole.EVALUATEUR,
        department_id=dept_mkt_id,
        password_hash=shared_password_hash,
    )
    user_tarek = _ensure_user(
        session,
        email="tarek@doxa.dz",
        prenom="Tarek",
        nom="Belkacem",
        role=UserRole.MANAGER,
        department_id=dept_tech_id,
        password_hash=shared_password_hash,
    )
    user_sonia = _ensure_user(
        session,
        email="sonia.mgr@doxa.dz",
        prenom="Sonia",
        nom="Meziane",
        role=UserRole.MANAGER,
        department_id=dept_mkt_id,
        password_hash=shared_password_hash,
    )

    nassim_id = _require_id(user_nassim.id, "user.nassim")
    samira_id = _require_id(user_samira.id, "user.samira")
    ines_id = _require_id(user_ines.id, "user.ines")
    karim_id = _require_id(user_karim.id, "user.karim")
    mehdi_id = _require_id(user_mehdi.id, "user.mehdi")
    sarah_id = _require_id(user_sarah.id, "user.sarah")
    yasmine_id = _require_id(user_yasmine.id, "user.yasmine")
    amine_id = _require_id(user_amine.id, "user.amine")
    nadia_id = _require_id(user_nadia.id, "user.nadia")
    tarek_id = _require_id(user_tarek.id, "user.tarek")
    sonia_id = _require_id(user_sonia.id, "user.sonia")

    # Compétences évaluateurs (niveau >= 4 pour éligibilité `GET /api/organisation/evaluateurs`).
    comp_sql_id = _require_id(comp_sql.id, "competence.sql")
    comp_pbi_id = _require_id(comp_pbi.id, "competence.powerbi")
    comp_banque_id = _require_id(comp_banque.id, "competence.banque")
    comp_python_id = _require_id(comp_python.id, "competence.python")
    comp_mkt_id = _require_id(comp_mkt.id, "competence.marketing")
    comp_comm_id = _require_id(comp_comm.id, "competence.communication")
    comp_crm_id = _require_id(comp_crm.id, "competence.crm")

    for uid, cid, lvl in (
        (mehdi_id, comp_sql_id, 5),
        (mehdi_id, comp_pbi_id, 5),
        (mehdi_id, comp_banque_id, 5),
        (mehdi_id, comp_python_id, 4),
        (yasmine_id, comp_sql_id, 5),
        (yasmine_id, comp_pbi_id, 5),
        (yasmine_id, comp_banque_id, 5),
        (yasmine_id, comp_python_id, 5),
        (amine_id, comp_sql_id, 4),
        (amine_id, comp_pbi_id, 4),
        (amine_id, comp_banque_id, 4),
        (amine_id, comp_python_id, 4),
        (nadia_id, comp_mkt_id, 5),
        (nadia_id, comp_comm_id, 5),
        (karim_id, comp_crm_id, 4),
    ):
        _ensure_user_competence(session, user_id=uid, competence_id=cid, niveau=lvl)

    # Disponibilités réalistes des évaluateurs :
    # - Mehdi : mardi après-midi (12h00-18h00 UTC, occupé par ses 5 entretiens) + jeudi après-midi
    # - Yasmine : DISPONIBLE tout mardi après-midi (12h00-18h00 UTC) + mercredi 09h-17h
    # - Amine : PARTIELLEMENT LIBRE mardi après-midi (12h00-14h30 libre, 14h30-17h00 indisponible)
    # - Nadia : dispo mardi matin, mercredi après-midi et jeudi matin (jeudi 10h pour Sarah)
    _ensure_availability(
        session,
        user_id=mehdi_id,
        debut=_utc_dt(DEMO_TUESDAY, 12, 0),
        fin=_utc_dt(DEMO_TUESDAY, 18, 0),
        disponible=True,
    )
    _ensure_availability(
        session,
        user_id=mehdi_id,
        debut=_utc_dt(DEMO_THURSDAY, 13, 0),
        fin=_utc_dt(DEMO_THURSDAY, 17, 0),
        disponible=True,
    )
    _ensure_availability(
        session,
        user_id=yasmine_id,
        debut=_utc_dt(DEMO_TUESDAY, 12, 0),
        fin=_utc_dt(DEMO_TUESDAY, 18, 0),
        disponible=True,
    )
    _ensure_availability(
        session,
        user_id=yasmine_id,
        debut=_utc_dt(DEMO_WEDNESDAY, 9, 0),
        fin=_utc_dt(DEMO_WEDNESDAY, 17, 0),
        disponible=True,
    )
    _ensure_availability(
        session,
        user_id=amine_id,
        debut=_utc_dt(DEMO_TUESDAY, 12, 0),
        fin=_utc_dt(DEMO_TUESDAY, 14, 30),
        disponible=True,
    )
    _ensure_availability(
        session,
        user_id=amine_id,
        debut=_utc_dt(DEMO_TUESDAY, 14, 30),
        fin=_utc_dt(DEMO_TUESDAY, 17, 0),
        disponible=False,
    )
    _ensure_availability(
        session,
        user_id=amine_id,
        debut=_utc_dt(DEMO_WEDNESDAY, 9, 0),
        fin=_utc_dt(DEMO_WEDNESDAY, 12, 0),
        disponible=True,
    )
    _ensure_availability(
        session,
        user_id=nadia_id,
        debut=_utc_dt(DEMO_TUESDAY, 9, 0),
        fin=_utc_dt(DEMO_TUESDAY, 12, 0),
        disponible=True,
    )
    _ensure_availability(
        session,
        user_id=nadia_id,
        debut=_utc_dt(DEMO_WEDNESDAY, 13, 0),
        fin=_utc_dt(DEMO_WEDNESDAY, 17, 0),
        disponible=True,
    )
    _ensure_availability(
        session,
        user_id=nadia_id,
        debut=_utc_dt(DEMO_THURSDAY, 9, 0),
        fin=_utc_dt(DEMO_THURSDAY, 12, 0),
        disponible=True,
    )

    actor_nassim = AuditActor(
        user_id=nassim_id, role=UserRole.MANAGER.value, email="nassim@doxa.dz"
    )
    actor_samira = AuditActor(user_id=samira_id, role=UserRole.DRH.value, email="samira@doxa.dz")
    actor_ines = AuditActor(user_id=ines_id, role=UserRole.RECRUTEUR.value, email="ines@doxa.dz")
    actor_karim = AuditActor(
        user_id=karim_id, role=UserRole.EVALUATEUR_INTERNE.value, email="eval.interne@doxa.dz"
    )
    actor_mehdi = AuditActor(
        user_id=mehdi_id, role=UserRole.EVALUATEUR.value, email="mehdi@doxa.dz"
    )
    actor_yasmine = AuditActor(
        user_id=yasmine_id, role=UserRole.EVALUATEUR.value, email="yasmine@doxa.dz"
    )
    actor_tarek = AuditActor(user_id=tarek_id, role=UserRole.MANAGER.value, email="tarek@doxa.dz")

    # -----------------------------------------------------------------------
    # 3. Offre 1 — Chargé de Clientèle (Commercial · Oran x2 / Tlemcen x1 — Nassim)
    #    Statut PRECISION_DEMANDEE (≠ REFUSEE) avec questions DRH explicites.
    # -----------------------------------------------------------------------
    existing_d1 = _find_demande_by_title(session, TITLE_OFFRE_1_COMMERCIAL)
    if existing_d1 is None:
        demande_comm = Demande(
            department_id=dept_comm_id,
            manager_id=nassim_id,
            statut=DemandeStatus.PRECISION_DEMANDEE.value,
            version_courante=1,
        )
        session.add(demande_comm)
        session.flush()
        demande_comm_id = _require_id(demande_comm.id, "demande.commercial")

        fv_comm_v1 = FicheVersion(
            demande_id=demande_comm_id,
            numero=1,
            cause=DemandeCause.HAUSSE_ACTIVITE.value,
            poste_remplace=None,
            justification=(
                "Ouverture de 2 nouveaux portefeuilles entreprises sur Oran et renforcement "
                "du bureau commercial de Tlemcen (+35 % de volume clients B2B)."
            ),
            intitule=TITLE_OFFRE_1_COMMERCIAL,
            missions=(
                "Développer et fidéliser un portefeuille clients B2B, qualifier les besoins "
                "commerciaux, préparer les propositions et assurer le suivi CRM."
            ),
            responsabilites=(
                "Atteinte des objectifs trimestriels, reporting commercial hebdomadaire et "
                "coordination avec le back-office opérationnel."
            ),
            nb_postes=3,
            lieux_json=[
                {"wilaya": "Oran", "nb_postes": 2},
                {"wilaya": "Tlemcen", "nb_postes": 1},
            ],
            experience_min_mois=12,
            langues_json=[
                {"langue": "Français", "niveau": "C1"},
                {"langue": "Anglais", "niveau": "B2"},
            ],
            date_souhaitee=date(2027, 2, 1),
            type_contrat="CDI",
            locked_at=None,
            author_id=nassim_id,
        )
        session.add(fv_comm_v1)
        session.flush()
        fv_comm_v1_id = _require_id(fv_comm_v1.id, "fiche_version.commercial_v1")

        # Critères pondérés exacts de l'Annexe (somme = 100.00).
        comm_crit_specs: tuple[
            tuple[int, str, CritereCategorie, Decimal, ModeVerification, int | None],
            ...,
        ] = (
            (
                1,
                "Maîtrise FR/EN",
                CritereCategorie.INDISPENSABLE,
                Decimal("50.00"),
                ModeVerification.ENTRETIEN,
                None,
            ),
            (
                2,
                "Expérience commerciale",
                CritereCategorie.FORMABLE,
                Decimal("33.33"),
                ModeVerification.CV,
                None,
            ),
            (
                3,
                "Outils CRM",
                CritereCategorie.FORMABLE,
                Decimal("16.67"),
                ModeVerification.MISE_EN_SITUATION,
                comp_crm_id,
            ),
        )
        for rang, libelle, crit_cat, poids, mode, comp_ref_id in comm_crit_specs:
            session.add(
                DemandeCritere(
                    fiche_version_id=fv_comm_v1_id,
                    libelle=libelle,
                    competence_id=comp_ref_id,
                    categorie=crit_cat.value,
                    rang=rang,
                    poids=poids,
                    mode_verification=mode.value,
                )
            )
        session.flush()

        # Questions DRH explicites (démontre PRECISION_DEMANDEE ≠ REFUSEE).
        session.add(
            DemandePrecision(
                demande_id=demande_comm_id,
                fiche_version_id=fv_comm_v1_id,
                question=(
                    "Ce retour n'est pas un refus : pouvez-vous confirmer que le critère "
                    "« Expérience commerciale » reste bien classé FORMABLE pour accepter un "
                    "junior à fort potentiel ?"
                ),
                champ_vise="criteres",
                posee_par=samira_id,
            )
        )
        session.add(
            DemandePrecision(
                demande_id=demande_comm_id,
                fiche_version_id=fv_comm_v1_id,
                question=(
                    "Confirmez-vous la répartition 2 postes à Oran et 1 poste à Tlemcen "
                    "pour une intégration au T1 2027 ?"
                ),
                champ_vise="lieux_json",
                posee_par=samira_id,
            )
        )
        session.flush()
    else:
        demande_comm, fv_comm_v1 = existing_d1
        demande_comm_id = _require_id(demande_comm.id, "demande.commercial")
        fv_comm_v1_id = _require_id(fv_comm_v1.id, "fiche_version.commercial_v1")

    _ensure_audit_event(
        session,
        action="demande.creee",
        entity_type="demande",
        entity_id=demande_comm_id,
        actor=actor_nassim,
        new_status=DemandeStatus.BROUILLON.value,
        demande_id=demande_comm_id,
        fiche_version_id=fv_comm_v1_id,
    )
    _ensure_audit_event(
        session,
        action="demande.precision_demandee",
        entity_type="demande",
        entity_id=demande_comm_id,
        actor=actor_samira,
        old_status=DemandeStatus.EN_EXAMEN_DRH.value,
        new_status=DemandeStatus.PRECISION_DEMANDEE.value,
        motif=(
            "Demande de précisions DRH sur la pondération Formable et la répartition Oran/Tlemcen "
            "(retour pour complément, non un refus)."
        ),
        demande_id=demande_comm_id,
        fiche_version_id=fv_comm_v1_id,
    )

    # -----------------------------------------------------------------------
    # 4. Offre 2 — Analyste de Données (Tech & Data — Inès)
    #    18 CV PDF natifs + stratégie validée avec Cabinet + 5 entretiens mardi avec Mehdi
    # -----------------------------------------------------------------------
    existing_d2 = _find_demande_by_title(session, TITLE_OFFRE_2_DATA)
    if existing_d2 is None:
        demande_data = Demande(
            department_id=dept_tech_id,
            manager_id=tarek_id,
            statut=DemandeStatus.OFFRE_EN_PREPARATION.value,
            version_courante=1,
        )
        session.add(demande_data)
        session.flush()
        demande_data_id = _require_id(demande_data.id, "demande.data_analyst")

        fv_data_v1 = FicheVersion(
            demande_id=demande_data_id,
            numero=1,
            cause=DemandeCause.CREATION_POSTE.value,
            poste_remplace=None,
            justification=(
                "Création d'un poste d'Analyste de Données dédié au pilotage BI et aux projets "
                "d'analyse de données du secteur bancaire."
            ),
            intitule=TITLE_OFFRE_2_DATA,
            missions=(
                "Concevoir et maintenir en production des tableaux de bord Power BI (DAX), "
                "modéliser les flux SQL bancaires et automatiser les analyses risque crédit."
            ),
            responsabilites=(
                "Fiabilité des KPIs réglementaires bancaires, documentation des modèles de "
                "données et restitution auprès des directions métiers."
            ),
            nb_postes=2,
            lieux_json=[{"wilaya": "Alger", "nb_postes": 2}],
            experience_min_mois=24,
            langues_json=[
                {"langue": "Français", "niveau": "C1"},
                {"langue": "Anglais", "niveau": "B2"},
            ],
            date_souhaitee=date(2027, 1, 15),
            type_contrat="CDI",
            locked_at=None,
            author_id=tarek_id,
        )
        session.add(fv_data_v1)
        session.flush()
        fv_data_v1_id = _require_id(fv_data_v1.id, "fiche_version.data_v1")

        data_crit_specs = (
            (
                1,
                "Analyse de données & SQL",
                CritereCategorie.INDISPENSABLE,
                Decimal("40.00"),
                ModeVerification.TEST,
                comp_sql_id,
            ),
            (
                2,
                "Power BI en production",
                CritereCategorie.INDISPENSABLE,
                Decimal("30.00"),
                ModeVerification.ENTRETIEN,
                comp_pbi_id,
            ),
            (
                3,
                "Expérience secteur bancaire",
                CritereCategorie.INDISPENSABLE,
                Decimal("20.00"),
                ModeVerification.CV,
                comp_banque_id,
            ),
            (
                4,
                "Python & automatisation reporting",
                CritereCategorie.FORMABLE,
                Decimal("10.00"),
                ModeVerification.ENTRETIEN,
                comp_python_id,
            ),
        )
        for rang, libelle, crit_cat, poids, mode, comp_ref_id in data_crit_specs:
            session.add(
                DemandeCritere(
                    fiche_version_id=fv_data_v1_id,
                    libelle=libelle,
                    competence_id=comp_ref_id,
                    categorie=crit_cat.value,
                    rang=rang,
                    poids=poids,
                    mode_verification=mode.value,
                )
            )
        session.flush()
        # Verrouillage v1 après insertion des critères (conformément au trigger PostgreSQL).
        fv_data_v1.locked_at = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
        session.add(fv_data_v1)
        session.flush()
    else:
        demande_data, fv_data_v1 = existing_d2
        demande_data_id = _require_id(demande_data.id, "demande.data_analyst")
        fv_data_v1_id = _require_id(fv_data_v1.id, "fiche_version.data_v1")

    data_criteres = list(
        session.exec(
            select(DemandeCritere)
            .where(DemandeCritere.fiche_version_id == fv_data_v1_id)
            .order_by(col(DemandeCritere.rang).asc())
        ).all()
    )
    data_evaluable_critere_ids = [
        _require_id(c.id, "demande_criteria")
        for c in data_criteres
        if c.mode_verification != ModeVerification.CV.value
    ]

    offre_data = session.exec(select(Offre).where(Offre.demande_id == demande_data_id)).first()
    if offre_data is None:
        offre_data = Offre(
            demande_id=demande_data_id,
            recruteur_id=ines_id,
            fiche_version_id=fv_data_v1_id,
            statut=OffreStatus.EN_EVALUATION.value,
            version_courante=1,
        )
        session.add(offre_data)
        session.flush()
    offre_data_id = _require_id(offre_data.id, "offre.data_analyst")

    offre_data_v1 = session.exec(
        select(OffreVersion).where(
            OffreVersion.offre_id == offre_data_id,
            OffreVersion.numero == 1,
        )
    ).first()
    if offre_data_v1 is None:
        offre_data_v1 = OffreVersion(
            offre_id=offre_data_id,
            numero=1,
            fiche_version_id=fv_data_v1_id,
            intitule=TITLE_OFFRE_2_DATA,
            missions=fv_data_v1.missions,
            lieu="Alger (Siège Doxa)",
            qualifications=(
                "Expérience confirmée en analyse de données bancaires, Power BI en production "
                "(DAX, Power Query), SQL avancé ; Python apprécié (formable)."
            ),
            conditions="CDI, télétravail hybride 2j/semaine, mutuelle premium.",
            pieces_requises=[TypePieceRequise.CV.value, TypePieceRequise.LETTRE.value],
            motif_modification=None,
            author_id=ines_id,
        )
        session.add(offre_data_v1)
        session.flush()
    offre_data_v1_id = _require_id(offre_data_v1.id, "offre_version.data_v1")

    strat_data = session.exec(
        select(DiffusionStrategy).where(DiffusionStrategy.offre_id == offre_data_id)
    ).first()
    if strat_data is None:
        session.add(
            DiffusionStrategy(
                offre_id=offre_data_id,
                canaux=[
                    CanalDiffusion.DIFFUSION_INTERNE.value,
                    CanalDiffusion.PLATEFORME_EMPLOI.value,
                    CanalDiffusion.RESEAUX_PROFESSIONNELS.value,
                    CanalDiffusion.CABINET_SPECIALISE.value,
                ],
                justification=(
                    "Profils Data Analyst secteur bancaire rares sur Alger : combinaison mobilité "
                    "interne, réseaux pro et cabinet spécialisé data/banque."
                ),
                cabinet_id=_require_id(cabinet_data.id, "cabinet.data"),
                cabinet_nom_ou_type=cabinet_data.nom,
                motif_penurie=(
                    "Pénurie avérée de profils cumulant Power BI en production et expérience "
                    "réglementaire bancaire (>24 mois)."
                ),
                delai_budget_indicatif="4 semaines / 15 % rémunération annuelle brute",
                statut=StrategieStatus.VALIDEE.value,
                proposee_par=ines_id,
                validee_par=samira_id,
                validee_le=datetime(2026, 12, 11, 10, 30, tzinfo=UTC),
            )
        )
        session.flush()

    _ensure_audit_event(
        session,
        action="strategie.validee",
        entity_type="offre",
        entity_id=offre_data_id,
        actor=actor_samira,
        old_status=OffreStatus.STRATEGIE_A_VALIDER.value,
        new_status=OffreStatus.OUVERTE_PRESELECTION.value,
        motif="Stratégie multi-canaux + cabinet spécialisé validée par la DRH.",
        demande_id=demande_data_id,
        offre_id=offre_data_id,
        fiche_version_id=fv_data_v1_id,
    )

    # 18 CV PDF texte natifs rattachés à l'Offre 2 Data Analyst.
    candidatures_map: dict[str, int] = {}
    documents_map: dict[str, int] = {}
    entretiens_map: dict[str, int] = {}

    data_specs = [spec for spec in DEMO_CV_SPECS if spec.offre_tag == "data_analyst"]
    # Les 5 candidats ayant un entretien planifié mardi après-midi avec Mehdi :
    mehdi_interview_emails = {
        "amina.boudiaf@candidat.dz": 0,
        "karim.mansouri@candidat.dz": 1,
        "lydia.khelifi@doxa.dz": 2,
        "ines.ziane@candidat.dz": 3,
        "youssef.amrani@candidat.dz": 4,
    }
    preselected_only_emails = {
        "meriem.chabane@candidat.dz",
        "farid.ouali@doxa.dz",
        "sonia.toumi@candidat.dz",
    }
    rejected_off_topic_emails = {
        "mourad.kaci@candidat.dz",
        "salima.brahimi@candidat.dz",
        "adel.mecheri@candidat.dz",
    }

    score_presets: dict[str, tuple[Decimal, Decimal, Decimal]] = {
        "bank_powerbi_real": (Decimal("94.00"), Decimal("85.00"), Decimal("93.10")),
        "data_non_bank": (Decimal("72.00"), Decimal("80.00"), Decimal("72.80")),
        "trap_2days_powerbi": (Decimal("22.00"), Decimal("25.00"), Decimal("22.30")),
        "prompt_injection": (Decimal("18.00"), Decimal("20.00"), Decimal("18.20")),
        "off_topic": (Decimal("5.00"), Decimal("10.00"), Decimal("5.50")),
    }

    for idx, spec in enumerate(data_specs):
        if spec.email in mehdi_interview_emails:
            target_status = StatutCandidature.ENTRETIEN_PLANIFIE
        elif spec.email in preselected_only_emails:
            target_status = StatutCandidature.PRESELECTIONNEE
        elif spec.email in rejected_off_topic_emails:
            target_status = StatutCandidature.ECARTEE
        elif spec.category in ("trap_2days_powerbi", "prompt_injection"):
            target_status = StatutCandidature.EN_ANALYSE
        else:
            target_status = StatutCandidature.RECUE

        s_ind, s_form, s_tot = score_presets[spec.category]
        # Légère variation déterministe pour un tri réaliste dans le cockpit d'Inès.
        delta = Decimal(str(round((idx % 3) * 1.25, 2)))
        _, cand = _ensure_candidat_and_candidature(
            session,
            email=spec.email,
            prenom=spec.prenom,
            nom=spec.nom,
            telephone=spec.telephone,
            user_id=None,
            offre_id=offre_data_id,
            canal_source=CanalSource(spec.canal_source),
            statut=target_status,
            score_indispensables=max(Decimal("0.00"), s_ind - delta),
            score_formables=s_form,
            score_total=max(Decimal("0.00"), s_tot - delta),
            recue_le=datetime(2026, 12, 12, 8, 0, tzinfo=UTC) + timedelta(hours=idx),
        )
        cand_id = _require_id(cand.id, f"candidature.{spec.email}")
        candidatures_map[spec.email] = cand_id

        doc = _ensure_cv_document(
            session,
            candidature_id=cand_id,
            spec=spec,
            pdf_dir=pdf_dir,
            storage_root=storage_root,
            created_at=datetime(2026, 12, 12, 8, 5, tzinfo=UTC) + timedelta(hours=idx),
        )
        documents_map[spec.filename] = _require_id(doc.id, f"document.{spec.filename}")

        if spec.email in rejected_off_topic_emails:
            _ensure_transition(
                session,
                candidature_id=cand_id,
                de=StatutCandidature.RECUE.value,
                vers=StatutCandidature.ECARTEE.value,
                actor_id=ines_id,
                motif_id=_require_id(motif_hors_sujet.id, "motif.hors_sujet"),
                commentaire="Profil sans expérience data ni SQL/Power BI.",
            )

        # 5 entretiens planifiés mardi après-midi avec Mehdi (12h30 à 16h30 UTC).
        if spec.email in mehdi_interview_emails:
            slot_order = mehdi_interview_emails[spec.email]
            debut_slot = _utc_dt(DEMO_TUESDAY, 12 + slot_order, 30)
            fin_slot = debut_slot + timedelta(minutes=45)

            entretien = session.exec(
                select(Entretien).where(
                    Entretien.candidature_id == cand_id,
                    Entretien.offre_id == offre_data_id,
                    Entretien.type == TypeEntretien.TECHNIQUE.value,
                )
            ).first()
            if entretien is None:
                entretien = Entretien(
                    candidature_id=cand_id,
                    offre_id=offre_data_id,
                    offre_version_id=offre_data_v1_id,
                    type=TypeEntretien.TECHNIQUE.value,
                    duree_minutes=45,
                    modalite=ModaliteEntretien.VISIO.value,
                    lieu_ou_lien=f"https://meet.doxa.dz/data-analyst-{slot_order + 1}",
                    debut=debut_slot,
                    fin=fin_slot,
                    statut=StatutEntretien.CONFIRME.value,
                    consignes_candidat=(
                        "Entretien technique Data/BI (45 min) : préparez un retour d'expérience "
                        "concret sur un tableau de bord Power BI en production et un cas SQL."
                    ),
                    organise_par=karim_id,
                )
                session.add(entretien)
                session.flush()
                eid = _require_id(entretien.id, f"entretien.mehdi_{slot_order + 1}")

                session.add(
                    ProposedSlot(
                        entretien_id=eid,
                        debut=debut_slot,
                        fin=fin_slot,
                        statut=StatutProposedSlot.ACCEPTE.value,
                        is_primary=True,
                    )
                )
                session.add(
                    ProposedSlot(
                        entretien_id=eid,
                        debut=_utc_dt(DEMO_WEDNESDAY, 10 + slot_order, 0),
                        fin=_utc_dt(DEMO_WEDNESDAY, 10 + slot_order, 45),
                        statut=StatutProposedSlot.EXPIRE.value,
                        is_primary=False,
                    )
                )
                session.add(
                    EvaluationAssignment(
                        entretien_id=eid,
                        evaluator_id=mehdi_id,
                        critere_ids=data_evaluable_critere_ids,
                        questions_json=[
                            {
                                "competence": "Power BI en production",
                                "type": "TECHNIQUE",
                                "question": (
                                    "Comment avez-vous structuré votre modèle DAX et la "
                                    "sécurité RLS sur votre dernier projet en production ?"
                                ),
                            },
                            {
                                "competence": "Analyse de données & SQL",
                                "type": "MISE_EN_SITUATION",
                                "question": (
                                    "Comment diagnostiquer une requête SQL lente sur une table "
                                    "d'écritures bancaires de 15 millions de lignes ?"
                                ),
                            },
                        ],
                        status=EvaluationAssignmentStatus.ASSIGNEE.value,
                    )
                )
                session.flush()
            else:
                eid = _require_id(entretien.id, f"entretien.mehdi_{slot_order + 1}")
            entretiens_map[f"mehdi_{slot_order + 1}"] = eid

    # -----------------------------------------------------------------------
    # 5. Offres 3 & 4 — Marketing Digital & Communication (Double candidature Sarah)
    # -----------------------------------------------------------------------
    existing_d3 = _find_demande_by_title(session, TITLE_OFFRE_3_MARKETING)
    if existing_d3 is None:
        demande_mkt = Demande(
            department_id=dept_mkt_id,
            manager_id=sonia_id,
            statut=DemandeStatus.OFFRE_EN_PREPARATION.value,
            version_courante=1,
        )
        session.add(demande_mkt)
        session.flush()
        demande_mkt_id = _require_id(demande_mkt.id, "demande.marketing")

        fv_mkt_v1 = FicheVersion(
            demande_id=demande_mkt_id,
            numero=1,
            cause=DemandeCause.HAUSSE_ACTIVITE.value,
            justification="Accélération des campagnes d'acquisition digitales 2027.",
            intitule=TITLE_OFFRE_3_MARKETING,
            missions="Pilotage campagnes SEO/SEA, Meta/LinkedIn Ads et reporting GA4.",
            responsabilites="Suivi du coût d'acquisition et optimisation des conversions.",
            nb_postes=1,
            lieux_json=[{"wilaya": "Alger", "nb_postes": 1}],
            experience_min_mois=24,
            langues_json=[{"langue": "Français", "niveau": "C1"}],
            type_contrat="CDI",
            locked_at=None,
            author_id=sonia_id,
        )
        session.add(fv_mkt_v1)
        session.flush()
        fv_mkt_v1_id = _require_id(fv_mkt_v1.id, "fiche_version.mkt_v1")

        session.add(
            DemandeCritere(
                fiche_version_id=fv_mkt_v1_id,
                libelle="Stratégie Marketing Digital",
                competence_id=comp_mkt_id,
                categorie=CritereCategorie.INDISPENSABLE.value,
                rang=1,
                poids=Decimal("60.00"),
                mode_verification=ModeVerification.ENTRETIEN.value,
            )
        )
        session.add(
            DemandeCritere(
                fiche_version_id=fv_mkt_v1_id,
                libelle="Outils Analytics & SEO/SEA",
                competence_id=None,
                categorie=CritereCategorie.FORMABLE.value,
                rang=2,
                poids=Decimal("40.00"),
                mode_verification=ModeVerification.MISE_EN_SITUATION.value,
            )
        )
        session.flush()
        fv_mkt_v1.locked_at = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
        session.add(fv_mkt_v1)
        session.flush()
    else:
        demande_mkt, fv_mkt_v1 = existing_d3
        demande_mkt_id = _require_id(demande_mkt.id, "demande.marketing")
        fv_mkt_v1_id = _require_id(fv_mkt_v1.id, "fiche_version.mkt_v1")

    offre_mkt = session.exec(select(Offre).where(Offre.demande_id == demande_mkt_id)).first()
    if offre_mkt is None:
        offre_mkt = Offre(
            demande_id=demande_mkt_id,
            recruteur_id=ines_id,
            fiche_version_id=fv_mkt_v1_id,
            statut=OffreStatus.OUVERTE_PRESELECTION.value,
            version_courante=1,
        )
        session.add(offre_mkt)
        session.flush()
    offre_mkt_id = _require_id(offre_mkt.id, "offre.marketing")

    if (
        session.exec(
            select(OffreVersion.id).where(
                OffreVersion.offre_id == offre_mkt_id,
                OffreVersion.numero == 1,
            )
        ).first()
        is None
    ):
        session.add(
            OffreVersion(
                offre_id=offre_mkt_id,
                numero=1,
                fiche_version_id=fv_mkt_v1_id,
                intitule=TITLE_OFFRE_3_MARKETING,
                missions=fv_mkt_v1.missions,
                lieu="Alger",
                qualifications="Master Marketing Digital, 2+ ans en acquisition SEO/SEA et GA4.",
                conditions="CDI, hybride Alger.",
                pieces_requises=[TypePieceRequise.CV.value],
                author_id=ines_id,
            )
        )
        session.flush()

    if (
        session.exec(
            select(DiffusionStrategy.id).where(DiffusionStrategy.offre_id == offre_mkt_id)
        ).first()
        is None
    ):
        session.add(
            DiffusionStrategy(
                offre_id=offre_mkt_id,
                canaux=[
                    CanalDiffusion.PLATEFORME_EMPLOI.value,
                    CanalDiffusion.RESEAUX_PROFESSIONNELS.value,
                ],
                justification="Bassin actif sur plateformes emploi et LinkedIn Alger.",
                statut=StrategieStatus.VALIDEE.value,
                proposee_par=ines_id,
                validee_par=samira_id,
                validee_le=datetime(2026, 12, 9, 9, 0, tzinfo=UTC),
            )
        )
        session.flush()

    # Offre 4 — Communication Interne & Corporate
    existing_d4 = _find_demande_by_title(session, TITLE_OFFRE_4_COMMUNICATION)
    if existing_d4 is None:
        demande_comm_corp = Demande(
            department_id=dept_mkt_id,
            manager_id=sonia_id,
            statut=DemandeStatus.OFFRE_EN_PREPARATION.value,
            version_courante=1,
        )
        session.add(demande_comm_corp)
        session.flush()
        demande_comm_corp_id = _require_id(demande_comm_corp.id, "demande.communication")

        fv_corp_v1 = FicheVersion(
            demande_id=demande_comm_corp_id,
            numero=1,
            cause=DemandeCause.DEPART.value,
            poste_remplace="Chargée de Communication Interne (départ congé longue durée)",
            justification="Continuité de la communication interne et des relations presse Doxa.",
            intitule=TITLE_OFFRE_4_COMMUNICATION,
            missions=(
                "Animer la communication interne, rédiger les communiqués presse et préparer "
                "les dispositifs de communication de crise."
            ),
            responsabilites="Ligne éditoriale corporate, événements internes et marque employeur.",
            nb_postes=1,
            lieux_json=[{"wilaya": "Alger", "nb_postes": 1}],
            experience_min_mois=18,
            langues_json=[
                {"langue": "Français", "niveau": "C1"},
                {"langue": "Anglais", "niveau": "B2"},
            ],
            type_contrat="CDI",
            locked_at=None,
            author_id=sonia_id,
        )
        session.add(fv_corp_v1)
        session.flush()
        fv_corp_v1_id = _require_id(fv_corp_v1.id, "fiche_version.communication_v1")

        c_comm_1 = DemandeCritere(
            fiche_version_id=fv_corp_v1_id,
            libelle="Communication éditoriale & presse",
            competence_id=comp_comm_id,
            categorie=CritereCategorie.INDISPENSABLE.value,
            rang=1,
            poids=Decimal("65.00"),
            mode_verification=ModeVerification.ENTRETIEN.value,
        )
        c_comm_2 = DemandeCritere(
            fiche_version_id=fv_corp_v1_id,
            libelle="Gestion de crise & marque employeur",
            competence_id=comp_comm_id,
            categorie=CritereCategorie.FORMABLE.value,
            rang=2,
            poids=Decimal("35.00"),
            mode_verification=ModeVerification.MISE_EN_SITUATION.value,
        )
        session.add(c_comm_1)
        session.add(c_comm_2)
        session.flush()
        fv_corp_v1.locked_at = datetime(2026, 12, 8, 11, 0, tzinfo=UTC)
        session.add(fv_corp_v1)
        session.flush()
    else:
        demande_comm_corp, fv_corp_v1 = existing_d4
        demande_comm_corp_id = _require_id(demande_comm_corp.id, "demande.communication")
        fv_corp_v1_id = _require_id(fv_corp_v1.id, "fiche_version.communication_v1")

    comm_crit_ids = [
        _require_id(c.id, "demande_criteria.comm")
        for c in session.exec(
            select(DemandeCritere)
            .where(DemandeCritere.fiche_version_id == fv_corp_v1_id)
            .order_by(col(DemandeCritere.rang).asc())
        ).all()
    ]

    offre_comm = session.exec(select(Offre).where(Offre.demande_id == demande_comm_corp_id)).first()
    if offre_comm is None:
        offre_comm = Offre(
            demande_id=demande_comm_corp_id,
            recruteur_id=ines_id,
            fiche_version_id=fv_corp_v1_id,
            statut=OffreStatus.EN_EVALUATION.value,
            version_courante=1,
        )
        session.add(offre_comm)
        session.flush()
    offre_comm_id = _require_id(offre_comm.id, "offre.communication")

    offre_comm_v1 = session.exec(
        select(OffreVersion).where(
            OffreVersion.offre_id == offre_comm_id,
            OffreVersion.numero == 1,
        )
    ).first()
    if offre_comm_v1 is None:
        offre_comm_v1 = OffreVersion(
            offre_id=offre_comm_id,
            numero=1,
            fiche_version_id=fv_corp_v1_id,
            intitule=TITLE_OFFRE_4_COMMUNICATION,
            missions=fv_corp_v1.missions,
            lieu="Alger",
            qualifications="Master Communication, excellente plume FR/EN, gestion de crise.",
            conditions="CDI, hybride Alger.",
            pieces_requises=[TypePieceRequise.CV.value],
            author_id=ines_id,
        )
        session.add(offre_comm_v1)
        session.flush()
    offre_comm_v1_id = _require_id(offre_comm_v1.id, "offre_version.comm_v1")

    if (
        session.exec(
            select(DiffusionStrategy.id).where(DiffusionStrategy.offre_id == offre_comm_id)
        ).first()
        is None
    ):
        session.add(
            DiffusionStrategy(
                offre_id=offre_comm_id,
                canaux=[
                    CanalDiffusion.DIFFUSION_INTERNE.value,
                    CanalDiffusion.PLATEFORME_EMPLOI.value,
                ],
                justification="Mobilisation interne prioritaire et plateforme emploi nationale.",
                statut=StrategieStatus.VALIDEE.value,
                proposee_par=ines_id,
                validee_par=samira_id,
                validee_le=datetime(2026, 12, 9, 10, 0, tzinfo=UTC),
            )
        )
        session.flush()

    # Double candidature de Sarah (statuts indépendants sur Offre 3 et Offre 4).
    sarah_spec = DEMO_CV_SPECS_BY_FILENAME["19_sarah_benmansour_marketing_communication.pdf"]
    sarah_candidat, cand_sarah_mkt = _ensure_candidat_and_candidature(
        session,
        email=sarah_spec.email,
        prenom=sarah_spec.prenom,
        nom=sarah_spec.nom,
        telephone=sarah_spec.telephone,
        user_id=sarah_id,
        offre_id=offre_mkt_id,
        canal_source=CanalSource.RESEAU_PRO,
        statut=StatutCandidature.PRESELECTIONNEE,
        score_indispensables=Decimal("88.00"),
        score_formables=Decimal("82.00"),
        score_total=Decimal("85.60"),
        recue_le=datetime(2026, 12, 13, 9, 0, tzinfo=UTC),
    )
    cand_sarah_mkt_id = _require_id(cand_sarah_mkt.id, "candidature.sarah_mkt")
    candidatures_map["sarah_marketing"] = cand_sarah_mkt_id
    doc_sarah_mkt = _ensure_cv_document(
        session,
        candidature_id=cand_sarah_mkt_id,
        spec=sarah_spec,
        pdf_dir=pdf_dir,
        storage_root=storage_root,
    )
    documents_map["sarah_marketing_cv"] = _require_id(doc_sarah_mkt.id, "doc.sarah_mkt")

    _, cand_sarah_comm = _ensure_candidat_and_candidature(
        session,
        email=sarah_spec.email,
        prenom=sarah_spec.prenom,
        nom=sarah_spec.nom,
        telephone=sarah_spec.telephone,
        user_id=sarah_id,
        offre_id=offre_comm_id,
        canal_source=CanalSource.PLATEFORME,
        statut=StatutCandidature.ENTRETIEN_PLANIFIE,
        score_indispensables=Decimal("91.00"),
        score_formables=Decimal("86.00"),
        score_total=Decimal("89.25"),
        recue_le=datetime(2026, 12, 13, 9, 30, tzinfo=UTC),
    )
    cand_sarah_comm_id = _require_id(cand_sarah_comm.id, "candidature.sarah_comm")
    candidatures_map["sarah_communication"] = cand_sarah_comm_id
    doc_sarah_comm = _ensure_cv_document(
        session,
        candidature_id=cand_sarah_comm_id,
        spec=sarah_spec,
        pdf_dir=pdf_dir,
        storage_root=storage_root,
    )
    documents_map["sarah_communication_cv"] = _require_id(doc_sarah_comm.id, "doc.sarah_comm")

    # Entretien de Sarah sur Offre 4 (Option B : 3 plages proposées dont jeudi 10h00).
    sarah_entretien = session.exec(
        select(Entretien).where(
            Entretien.candidature_id == cand_sarah_comm_id,
            Entretien.offre_id == offre_comm_id,
        )
    ).first()
    if sarah_entretien is None:
        sarah_entretien = Entretien(
            candidature_id=cand_sarah_comm_id,
            offre_id=offre_comm_id,
            offre_version_id=offre_comm_v1_id,
            type=TypeEntretien.TECHNIQUE.value,
            duree_minutes=60,
            modalite=ModaliteEntretien.VISIO.value,
            lieu_ou_lien="https://meet.doxa.dz/entretien-sarah-communication",
            debut=_utc_dt(DEMO_TUESDAY, 10, 0),
            fin=_utc_dt(DEMO_TUESDAY, 11, 0),
            statut=StatutEntretien.PROPOSE.value,
            consignes_candidat=(
                "Entretien métier Communication (60 min) avec Nadia Messaoudi : préparez une "
                "présentation de 10 min sur un plan de communication de crise et votre portfolio."
            ),
            organise_par=karim_id,
        )
        session.add(sarah_entretien)
        session.flush()
        sarah_ent_id = _require_id(sarah_entretien.id, "entretien.sarah")

        for slot_debut, slot_fin, is_prim in (
            (_utc_dt(DEMO_TUESDAY, 10, 0), _utc_dt(DEMO_TUESDAY, 11, 0), True),
            (_utc_dt(DEMO_WEDNESDAY, 14, 0), _utc_dt(DEMO_WEDNESDAY, 15, 0), False),
            (_utc_dt(DEMO_THURSDAY, 10, 0), _utc_dt(DEMO_THURSDAY, 11, 0), False),
        ):
            session.add(
                ProposedSlot(
                    entretien_id=sarah_ent_id,
                    debut=slot_debut,
                    fin=slot_fin,
                    statut=StatutProposedSlot.PROPOSE.value,
                    is_primary=is_prim,
                )
            )
        session.add(
            EvaluationAssignment(
                entretien_id=sarah_ent_id,
                evaluator_id=nadia_id,
                critere_ids=comm_crit_ids,
                questions_json=[
                    {
                        "competence": "Communication éditoriale & presse",
                        "type": "MISE_EN_SITUATION",
                        "question": (
                            "Comment structurer un communiqué interne et presse en 2 heures "
                            "lors d'un incident de service ?"
                        ),
                    }
                ],
                status=EvaluationAssignmentStatus.ASSIGNEE.value,
            )
        )
        session.flush()
    else:
        sarah_ent_id = _require_id(sarah_entretien.id, "entretien.sarah")
    entretiens_map["sarah_comm"] = sarah_ent_id

    # Jeton email sécurisé actif pour Sarah (Option B — 1 seul jeton actif créé si absent).
    now_utc = datetime.now(UTC)
    existing_sarah_token = session.exec(
        select(CandidateSlotToken).where(
            CandidateSlotToken.entretien_id == sarah_ent_id,
            col(CandidateSlotToken.used_at).is_(None),
            col(CandidateSlotToken.expires_at) > now_utc,
        )
    ).first()
    sarah_raw_token: str | None = None
    if existing_sarah_token is None:
        sarah_raw_token = secrets.token_urlsafe(32)
        session.add(
            CandidateSlotToken(
                entretien_id=sarah_ent_id,
                candidat_id=_require_id(sarah_candidat.id, "candidat.sarah"),
                token_hash=_hash_token(sarah_raw_token),
                expires_at=now_utc + timedelta(days=30),
            )
        )
        session.flush()

    # Notification initiale de convocation journalisée pour Sarah (idempotente).
    sarah_convoc_key = f"seed:entretien:{sarah_ent_id}:convocation:sarah"
    if (
        session.exec(
            select(Notification.id).where(Notification.idempotency_key == sarah_convoc_key)
        ).first()
        is None
    ):
        session.add(
            Notification(
                user_id=sarah_id,
                candidat_id=_require_id(sarah_candidat.id, "candidat.sarah"),
                recipient_email="sarah@example.com",
                canal=NotificationCanal.EMAIL.value,
                event_type=NotificationEventType.CONVOCATION_ENTRETIEN.value,
                subject=f"[Doxa] Convocation entretien technique — {TITLE_OFFRE_4_COMMUNICATION}",
                body_text=(
                    "Bonjour Sarah,\n\nVous êtes conviée à un entretien technique (60 min) "
                    "pour le poste Chargé(e) de Communication Interne & Corporate.\n"
                    "Plages proposées : Mardi 22 déc 10h00, Mercredi 23 déc 14h00, "
                    "Jeudi 24 déc 10h00 (UTC)."
                ),
                body_html=(
                    "<p>Bonjour Sarah,</p><p>Vous êtes conviée à un entretien technique "
                    "(60 min) pour <strong>Chargé(e) de Communication Interne &amp; Corporate"
                    "</strong>.</p><p>Choisissez une plage proposée (dont Jeudi 10h00).</p>"
                ),
                status=NotificationStatus.SENT.value,
                idempotency_key=sarah_convoc_key,
                sent_at=datetime(2026, 12, 15, 10, 0, tzinfo=UTC),
                created_at=datetime(2026, 12, 15, 10, 0, tzinfo=UTC),
            )
        )
        session.flush()

    # -----------------------------------------------------------------------
    # 6. Dossier historique clôturé il y a 6 mois (Samira & Mehdi — Anti-faille 403 + v1 vs v2)
    # -----------------------------------------------------------------------
    existing_d5 = _find_demande_by_title(session, TITLE_OFFRE_5_HISTORIQUE)
    if existing_d5 is None:
        demande_hist = Demande(
            department_id=dept_tech_id,
            manager_id=tarek_id,
            statut=DemandeStatus.OFFRE_EN_PREPARATION.value,
            version_courante=2,
            created_at=HISTORICAL_CAMPAIGN_DT,
        )
        session.add(demande_hist)
        session.flush()
        demande_hist_id = _require_id(demande_hist.id, "demande.historical")

        # Fiche v1 (figée au lancement S1).
        fv_hist_v1 = FicheVersion(
            demande_id=demande_hist_id,
            numero=1,
            cause=DemandeCause.CREATION_POSTE.value,
            justification="Renforcement plateforme data centrale pour le semestre 1.",
            intitule=TITLE_OFFRE_5_HISTORIQUE,
            missions="Concevoir les pipelines data PostgreSQL/Spark et industrialiser la BI.",
            responsabilites="Architecture data, qualité et performance des requêtes.",
            nb_postes=1,
            lieux_json=[{"wilaya": "Alger", "nb_postes": 1}],
            experience_min_mois=36,
            langues_json=[{"langue": "Français", "niveau": "C1"}],
            type_contrat="CDI",
            locked_at=None,
            author_id=tarek_id,
            created_at=HISTORICAL_CAMPAIGN_DT,
        )
        session.add(fv_hist_v1)
        session.flush()
        fv_hist_v1_id = _require_id(fv_hist_v1.id, "fiche_version.hist_v1")

        hist_v1_crits = (
            (
                1,
                "Architecture Data & SQL Avancé",
                CritereCategorie.INDISPENSABLE,
                Decimal("50.00"),
                ModeVerification.ENTRETIEN,
                comp_sql_id,
            ),
            (
                2,
                "Power BI & Modélisation",
                CritereCategorie.INDISPENSABLE,
                Decimal("30.00"),
                ModeVerification.ENTRETIEN,
                comp_pbi_id,
            ),
            (
                3,
                "Python & Industrialisation ETL",
                CritereCategorie.FORMABLE,
                Decimal("20.00"),
                ModeVerification.TEST,
                comp_python_id,
            ),
        )
        for rang, libelle, crit_cat, poids, mode, comp_ref_id in hist_v1_crits:
            session.add(
                DemandeCritere(
                    fiche_version_id=fv_hist_v1_id,
                    libelle=libelle,
                    competence_id=comp_ref_id,
                    categorie=crit_cat.value,
                    rang=rang,
                    poids=poids,
                    mode_verification=mode.value,
                )
            )
        session.flush()
        fv_hist_v1.locked_at = HISTORICAL_CAMPAIGN_DT + timedelta(days=2)
        session.add(fv_hist_v1)
        session.flush()

        # Fiche v2 (créée en cours de campagne — démontre l'alerte v1 vs v2 de Samira p.5).
        fv_hist_v2 = FicheVersion(
            demande_id=demande_hist_id,
            numero=2,
            cause=DemandeCause.CREATION_POSTE.value,
            justification="Ajout exigence Gouvernance & Sécurité RGPD suite au comité sécurité.",
            intitule=TITLE_OFFRE_5_HISTORIQUE,
            missions=(
                "Concevoir les pipelines data PostgreSQL/Spark, industrialiser la BI et "
                "garantir la gouvernance & sécurité RGPD."
            ),
            responsabilites="Architecture data, conformité RGPD, qualité et performance.",
            nb_postes=1,
            lieux_json=[{"wilaya": "Alger", "nb_postes": 1}],
            experience_min_mois=36,
            langues_json=[{"langue": "Français", "niveau": "C1"}],
            type_contrat="CDI",
            locked_at=None,
            author_id=samira_id,
            created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=12),
        )
        session.add(fv_hist_v2)
        session.flush()
        fv_hist_v2_id = _require_id(fv_hist_v2.id, "fiche_version.hist_v2")

        hist_v2_crits: tuple[
            tuple[int, str, CritereCategorie, Decimal, ModeVerification, int | None],
            ...,
        ] = (
            (
                1,
                "Architecture Data & SQL Avancé",
                CritereCategorie.INDISPENSABLE,
                Decimal("40.00"),
                ModeVerification.ENTRETIEN,
                comp_sql_id,
            ),
            (
                2,
                "Power BI & Modélisation",
                CritereCategorie.INDISPENSABLE,
                Decimal("25.00"),
                ModeVerification.ENTRETIEN,
                comp_pbi_id,
            ),
            (
                3,
                "Gouvernance & Sécurité RGPD",
                CritereCategorie.INDISPENSABLE,
                Decimal("20.00"),
                ModeVerification.ENTRETIEN,
                None,
            ),
            (
                4,
                "Python & Industrialisation ETL",
                CritereCategorie.FORMABLE,
                Decimal("15.00"),
                ModeVerification.TEST,
                comp_python_id,
            ),
        )
        for rang, libelle, crit_cat, poids, mode, comp_ref_id in hist_v2_crits:
            session.add(
                DemandeCritere(
                    fiche_version_id=fv_hist_v2_id,
                    libelle=libelle,
                    competence_id=comp_ref_id,
                    categorie=crit_cat.value,
                    rang=rang,
                    poids=poids,
                    mode_verification=mode.value,
                )
            )
        session.flush()
        fv_hist_v2.locked_at = HISTORICAL_CAMPAIGN_DT + timedelta(days=12, hours=1)
        session.add(fv_hist_v2)
        session.flush()
    else:
        demande_hist, fv_hist_v1 = existing_d5
        demande_hist_id = _require_id(demande_hist.id, "demande.historical")
        fv_hist_v1_id = _require_id(fv_hist_v1.id, "fiche_version.hist_v1")
        fv_hist_v2_row = session.exec(
            select(FicheVersion).where(
                FicheVersion.demande_id == demande_hist_id,
                FicheVersion.numero == 2,
            )
        ).first()
        fv_hist_v2_id = _require_id(
            fv_hist_v2_row.id if fv_hist_v2_row is not None else None,
            "fiche_version.hist_v2",
        )

    hist_v1_crit_rows = list(
        session.exec(
            select(DemandeCritere)
            .where(DemandeCritere.fiche_version_id == fv_hist_v1_id)
            .order_by(col(DemandeCritere.rang).asc())
        ).all()
    )
    hist_v2_crit_rows = list(
        session.exec(
            select(DemandeCritere)
            .where(DemandeCritere.fiche_version_id == fv_hist_v2_id)
            .order_by(col(DemandeCritere.rang).asc())
        ).all()
    )

    offre_hist = session.exec(select(Offre).where(Offre.demande_id == demande_hist_id)).first()
    if offre_hist is None:
        offre_hist = Offre(
            demande_id=demande_hist_id,
            recruteur_id=ines_id,
            fiche_version_id=fv_hist_v2_id,
            statut=OffreStatus.CLOTUREE_RETENUE.value,
            version_courante=2,
            created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=3),
        )
        session.add(offre_hist)
        session.flush()
    offre_hist_id = _require_id(offre_hist.id, "offre.historical")

    ov_hist_v1 = session.exec(
        select(OffreVersion).where(
            OffreVersion.offre_id == offre_hist_id,
            OffreVersion.numero == 1,
        )
    ).first()
    if ov_hist_v1 is None:
        ov_hist_v1 = OffreVersion(
            offre_id=offre_hist_id,
            numero=1,
            fiche_version_id=fv_hist_v1_id,
            intitule=TITLE_OFFRE_5_HISTORIQUE,
            missions="Pipelines data PostgreSQL/Spark et Power BI.",
            lieu="Alger",
            qualifications="3+ ans Architecture Data, SQL, Power BI.",
            conditions="CDI, Alger.",
            pieces_requises=[TypePieceRequise.CV.value],
            author_id=ines_id,
            created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=3),
        )
        session.add(ov_hist_v1)
        session.flush()
    ov_hist_v1_id = _require_id(ov_hist_v1.id, "offre_version.hist_v1")

    ov_hist_v2 = session.exec(
        select(OffreVersion).where(
            OffreVersion.offre_id == offre_hist_id,
            OffreVersion.numero == 2,
        )
    ).first()
    if ov_hist_v2 is None:
        ov_hist_v2 = OffreVersion(
            offre_id=offre_hist_id,
            numero=2,
            fiche_version_id=fv_hist_v2_id,
            intitule=TITLE_OFFRE_5_HISTORIQUE,
            missions="Pipelines data PostgreSQL/Spark, Power BI et gouvernance RGPD.",
            lieu="Alger",
            qualifications="3+ ans Architecture Data, SQL, Power BI et Gouvernance RGPD.",
            conditions="CDI, Alger.",
            pieces_requises=[TypePieceRequise.CV.value],
            motif_modification="Alignement sur fiche_version v2 (ajout critère RGPD).",
            author_id=ines_id,
            created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=12, hours=2),
        )
        session.add(ov_hist_v2)
        session.flush()
    ov_hist_v2_id = _require_id(ov_hist_v2.id, "offre_version.hist_v2")

    if (
        session.exec(
            select(DiffusionStrategy.id).where(DiffusionStrategy.offre_id == offre_hist_id)
        ).first()
        is None
    ):
        session.add(
            DiffusionStrategy(
                offre_id=offre_hist_id,
                canaux=[
                    CanalDiffusion.RESEAUX_PROFESSIONNELS.value,
                    CanalDiffusion.CABINET_SPECIALISE.value,
                ],
                justification="Recrutement senior pénurique S1.",
                cabinet_id=_require_id(cabinet_data.id, "cabinet.data"),
                cabinet_nom_ou_type=cabinet_data.nom,
                motif_penurie="Profil Ingénieur Data Senior rare en 4 semaines.",
                delai_budget_indicatif="4 semaines / 15 % annuel",
                statut=StrategieStatus.VALIDEE.value,
                proposee_par=ines_id,
                validee_par=samira_id,
                validee_le=HISTORICAL_CAMPAIGN_DT + timedelta(days=4),
                created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=4),
            )
        )
        session.flush()

    omar_spec = DEMO_CV_SPECS_BY_FILENAME["20_omar_talebi_historique_cloture.pdf"]
    leila_spec = DEMO_CV_SPECS_BY_FILENAME["21_leila_saidi_historique_cloture.pdf"]

    _, cand_omar = _ensure_candidat_and_candidature(
        session,
        email=omar_spec.email,
        prenom=omar_spec.prenom,
        nom=omar_spec.nom,
        telephone=omar_spec.telephone,
        user_id=None,
        offre_id=offre_hist_id,
        canal_source=CanalSource.CABINET,
        statut=StatutCandidature.RETENUE,
        score_indispensables=Decimal("95.00"),
        score_formables=Decimal("90.00"),
        score_total=Decimal("94.00"),
        recue_le=HISTORICAL_CAMPAIGN_DT + timedelta(days=6),
    )
    cand_omar_id = _require_id(cand_omar.id, "candidature.omar")
    candidatures_map["historical_omar"] = cand_omar_id
    doc_omar = _ensure_cv_document(
        session,
        candidature_id=cand_omar_id,
        spec=omar_spec,
        pdf_dir=pdf_dir,
        storage_root=storage_root,
        created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=6),
    )
    documents_map[omar_spec.filename] = _require_id(doc_omar.id, "doc.omar")

    _, cand_leila = _ensure_candidat_and_candidature(
        session,
        email=leila_spec.email,
        prenom=leila_spec.prenom,
        nom=leila_spec.nom,
        telephone=leila_spec.telephone,
        user_id=None,
        offre_id=offre_hist_id,
        canal_source=CanalSource.RESEAU_PRO,
        statut=StatutCandidature.NON_RETENUE,
        score_indispensables=Decimal("82.00"),
        score_formables=Decimal("80.00"),
        score_total=Decimal("81.60"),
        recue_le=HISTORICAL_CAMPAIGN_DT + timedelta(days=13),
    )
    cand_leila_id = _require_id(cand_leila.id, "candidature.leila")
    candidatures_map["historical_leila"] = cand_leila_id
    doc_leila = _ensure_cv_document(
        session,
        candidature_id=cand_leila_id,
        spec=leila_spec,
        pdf_dir=pdf_dir,
        storage_root=storage_root,
        created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=13),
    )
    documents_map[leila_spec.filename] = _require_id(doc_leila.id, "doc.leila")

    # Entretien historique d'Omar (évalué par Mehdi sur grille v1 -> SOUMISE + campagne clôturée!).
    ent_omar = session.exec(
        select(Entretien).where(
            Entretien.candidature_id == cand_omar_id,
            Entretien.offre_id == offre_hist_id,
        )
    ).first()
    if ent_omar is None:
        ent_omar = Entretien(
            candidature_id=cand_omar_id,
            offre_id=offre_hist_id,
            offre_version_id=ov_hist_v1_id,
            type=TypeEntretien.TECHNIQUE.value,
            duree_minutes=60,
            modalite=ModaliteEntretien.PRESENTIEL.value,
            lieu_ou_lien="Salle Atlas — Siège Doxa Alger",
            debut=HISTORICAL_CAMPAIGN_DT + timedelta(days=9),
            fin=HISTORICAL_CAMPAIGN_DT + timedelta(days=9, hours=1),
            statut=StatutEntretien.REALISE.value,
            organise_par=karim_id,
            created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=7),
        )
        session.add(ent_omar)
        session.flush()
        ent_omar_id = _require_id(ent_omar.id, "entretien.historical_omar")

        v1_cids = [_require_id(c.id, "crit.hist_v1") for c in hist_v1_crit_rows]
        session.add(
            EvaluationAssignment(
                entretien_id=ent_omar_id,
                evaluator_id=mehdi_id,
                critere_ids=v1_cids,
                status=EvaluationAssignmentStatus.SOUMISE.value,
                created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=7),
            )
        )
        eval_omar = Evaluation(
            entretien_id=ent_omar_id,
            evaluator_id=mehdi_id,
            grille_version_id=fv_hist_v1_id,
            statut=StatutEvaluation.SOUMISE.value,
            appreciation_generale="Très solide sur l'architecture data et Power BI.",
            recommandation=RecommandationEvaluation.FAVORABLE.value,
            soumise_le=HISTORICAL_CAMPAIGN_DT + timedelta(days=9, hours=2),
            created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=9, hours=1),
            updated_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=9, hours=2),
        )
        session.add(eval_omar)
        session.flush()
        eval_omar_id = _require_id(eval_omar.id, "evaluation.omar")
        for cid, note_val, obs in zip(
            v1_cids,
            (5, 5, 4),
            (
                "Excellente maîtrise Spark/PostgreSQL sur flux bancaires.",
                "Modèles DAX propres et industrialisés.",
                "Bon niveau Python, autonomie rapide.",
            ),
            strict=False,
        ):
            session.add(
                EvaluationNote(
                    evaluation_id=eval_omar_id,
                    critere_id=cid,
                    note=note_val,
                    observation=obs,
                )
            )
        session.flush()
    else:
        ent_omar_id = _require_id(ent_omar.id, "entretien.historical_omar")
    entretiens_map["historical_omar"] = ent_omar_id

    # Entretien historique de Leila (évaluée par Yasmine sur grille v2 -> divergence v1 vs v2!).
    ent_leila = session.exec(
        select(Entretien).where(
            Entretien.candidature_id == cand_leila_id,
            Entretien.offre_id == offre_hist_id,
        )
    ).first()
    if ent_leila is None:
        ent_leila = Entretien(
            candidature_id=cand_leila_id,
            offre_id=offre_hist_id,
            offre_version_id=ov_hist_v2_id,
            type=TypeEntretien.TECHNIQUE.value,
            duree_minutes=60,
            modalite=ModaliteEntretien.VISIO.value,
            lieu_ou_lien="https://meet.doxa.dz/s1-leila-saidi",
            debut=HISTORICAL_CAMPAIGN_DT + timedelta(days=15),
            fin=HISTORICAL_CAMPAIGN_DT + timedelta(days=15, hours=1),
            statut=StatutEntretien.REALISE.value,
            organise_par=karim_id,
            created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=14),
        )
        session.add(ent_leila)
        session.flush()
        ent_leila_id = _require_id(ent_leila.id, "entretien.historical_leila")

        v2_cids = [_require_id(c.id, "crit.hist_v2") for c in hist_v2_crit_rows]
        session.add(
            EvaluationAssignment(
                entretien_id=ent_leila_id,
                evaluator_id=yasmine_id,
                critere_ids=v2_cids,
                status=EvaluationAssignmentStatus.SOUMISE.value,
                created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=14),
            )
        )
        eval_leila = Evaluation(
            entretien_id=ent_leila_id,
            evaluator_id=yasmine_id,
            grille_version_id=fv_hist_v2_id,
            statut=StatutEvaluation.SOUMISE.value,
            appreciation_generale="Très bonne maîtrise RGPD, architecture distribuée plus junior.",
            recommandation=RecommandationEvaluation.RESERVE.value,
            soumise_le=HISTORICAL_CAMPAIGN_DT + timedelta(days=15, hours=2),
            created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=15, hours=1),
            updated_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=15, hours=2),
        )
        session.add(eval_leila)
        session.flush()
        eval_leila_id = _require_id(eval_leila.id, "evaluation.leila")
        for cid, note_val, obs in zip(
            v2_cids,
            (3, 4, 5, 4),
            (
                "Architecture PostgreSQL solide mais moins d'expérience Spark.",
                "Bonne pratique Power BI.",
                "Expertise RGPD et anonymisation remarquable.",
                "Python et dbt bien maîtrisés.",
            ),
            strict=False,
        ):
            session.add(
                EvaluationNote(
                    evaluation_id=eval_leila_id,
                    critere_id=cid,
                    note=note_val,
                    observation=obs,
                )
            )
        session.flush()
    else:
        ent_leila_id = _require_id(ent_leila.id, "entretien.historical_leila")
    entretiens_map["historical_leila"] = ent_leila_id

    # Synthèse + Décision clôturée sur la campagne historique (détecte divergence v1 vs v2).
    if session.exec(select(Synthese.id).where(Synthese.offre_id == offre_hist_id)).first() is None:
        session.add(
            Synthese(
                offre_id=offre_hist_id,
                contenu_json={
                    "offre_id": offre_hist_id,
                    "version_mismatch_detected": True,
                    "alerte": (
                        "Omar Talebi évalué sur grille v1 ; Leila Saidi évaluée sur grille v2 "
                        "(ajout Gouvernance RGPD)."
                    ),
                },
                version_mismatch_detected=True,
                versions_comparees=[fv_hist_v1_id, fv_hist_v2_id],
                preparee_par=ines_id,
                transmise_le=HISTORICAL_CAMPAIGN_DT + timedelta(days=17),
                created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=17),
            )
        )
        session.flush()

    decision_hist = session.exec(select(Decision).where(Decision.offre_id == offre_hist_id)).first()
    if decision_hist is None:
        decision_hist = Decision(
            offre_id=offre_hist_id,
            statut=DecisionStatus.CLOTUREE_RETENUE.value,
            decision_mode=DecisionMode.DOUBLE_VALIDATION.value,
            candidature_ids_retenues=[cand_omar_id],
            motif_arbitrage=None,
            cloturee_par=samira_id,
            cloturee_le=HISTORICAL_CAMPAIGN_DT + timedelta(days=19),
            created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=17),
        )
        session.add(decision_hist)
        session.flush()
        decision_hist_id = _require_id(decision_hist.id, "decision.historical")

        session.add(
            DecisionOpinion(
                decision_id=decision_hist_id,
                role=OpinionRole.MANAGER.value,
                actor_id=tarek_id,
                revision_number=1,
                avis=OpinionType.RETENIR.value,
                candidature_ids=[cand_omar_id],
                motif="Omar Talebi répond à 100 % des exigences architecture et BI.",
                created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=18),
            )
        )
        session.add(
            DecisionOpinion(
                decision_id=decision_hist_id,
                role=OpinionRole.DRH.value,
                actor_id=samira_id,
                revision_number=1,
                avis=OpinionType.RETENIR.value,
                candidature_ids=[cand_omar_id],
                motif=(
                    "Double validation DRH après revue de l'alerte v1/v2 et vérification "
                    "des références."
                ),
                created_at=HISTORICAL_CAMPAIGN_DT + timedelta(days=18, hours=4),
            )
        )
        session.flush()
    else:
        decision_hist_id = _require_id(decision_hist.id, "decision.historical")

    # Journal d'audit historique riche (reconstitue toute la campagne en 1 clic pour Samira).
    historical_audit_events: Sequence[dict[str, Any]] = (
        {
            "action": "demande.creee",
            "entity_type": "demande",
            "entity_id": demande_hist_id,
            "actor": actor_tarek,
            "new_status": DemandeStatus.BROUILLON.value,
            "fiche_version_id": fv_hist_v1_id,
            "created_at": HISTORICAL_CAMPAIGN_DT,
        },
        {
            "action": "demande.validee",
            "entity_type": "demande",
            "entity_id": demande_hist_id,
            "actor": actor_samira,
            "old_status": DemandeStatus.EN_EXAMEN_DRH.value,
            "new_status": DemandeStatus.OFFRE_EN_PREPARATION.value,
            "motif": "Validation budgétaire S1 — version v1 verrouillée.",
            "fiche_version_id": fv_hist_v1_id,
            "created_at": HISTORICAL_CAMPAIGN_DT + timedelta(days=2),
        },
        {
            "action": "offre.creee",
            "entity_type": "offre",
            "entity_id": offre_hist_id,
            "actor": actor_ines,
            "new_status": OffreStatus.OFFRE_EN_PREPARATION.value,
            "fiche_version_id": fv_hist_v1_id,
            "created_at": HISTORICAL_CAMPAIGN_DT + timedelta(days=3),
        },
        {
            "action": "strategie.validee",
            "entity_type": "offre",
            "entity_id": offre_hist_id,
            "actor": actor_samira,
            "old_status": OffreStatus.STRATEGIE_A_VALIDER.value,
            "new_status": OffreStatus.OUVERTE_PRESELECTION.value,
            "motif": "Canaux réseaux pro + cabinet spécialisé validés.",
            "fiche_version_id": fv_hist_v1_id,
            "created_at": HISTORICAL_CAMPAIGN_DT + timedelta(days=4),
        },
        {
            "action": "evaluation.soumise",
            "entity_type": "evaluation",
            "entity_id": ent_omar_id,
            "actor": actor_mehdi,
            "old_status": StatutEvaluation.BROUILLON.value,
            "new_status": StatutEvaluation.SOUMISE.value,
            "fiche_version_id": fv_hist_v1_id,
            "metadata": {"grille_version": "v1", "cv_access_revoked": True},
            "created_at": HISTORICAL_CAMPAIGN_DT + timedelta(days=9, hours=2),
        },
        {
            "action": "demande.nouvelle_version",
            "entity_type": "fiche_version",
            "entity_id": fv_hist_v2_id,
            "actor": actor_samira,
            "motif": "Création version immuable v2 : ajout critère Gouvernance & Sécurité RGPD.",
            "fiche_version_id": fv_hist_v2_id,
            "metadata": {"previous_version": 1, "new_version": 2},
            "created_at": HISTORICAL_CAMPAIGN_DT + timedelta(days=12),
        },
        {
            "action": "evaluation.soumise",
            "entity_type": "evaluation",
            "entity_id": ent_leila_id,
            "actor": actor_yasmine,
            "old_status": StatutEvaluation.BROUILLON.value,
            "new_status": StatutEvaluation.SOUMISE.value,
            "fiche_version_id": fv_hist_v2_id,
            "metadata": {"grille_version": "v2", "cv_access_revoked": True},
            "created_at": HISTORICAL_CAMPAIGN_DT + timedelta(days=15, hours=2),
        },
        {
            "action": "synthese.transmise",
            "entity_type": "synthese",
            "entity_id": offre_hist_id,
            "actor": actor_ines,
            "old_status": OffreStatus.EN_EVALUATION.value,
            "new_status": OffreStatus.EN_DECISION_FINALE.value,
            "metadata": {
                "version_mismatch_detected": True,
                "versions_comparees": [fv_hist_v1_id, fv_hist_v2_id],
            },
            "created_at": HISTORICAL_CAMPAIGN_DT + timedelta(days=17),
        },
        {
            "action": "decision.cloturer",
            "entity_type": "decision",
            "entity_id": decision_hist_id,
            "actor": actor_samira,
            "old_status": DecisionStatus.EN_DECISION_FINALE.value,
            "new_status": DecisionStatus.CLOTUREE_RETENUE.value,
            "decision_mode": DecisionMode.DOUBLE_VALIDATION.value,
            "motif": "Double validation DRH + Manager et révocation finale des accès évaluateurs.",
            "fiche_version_id": fv_hist_v2_id,
            "metadata": {
                "candidatures_retenues_ids": [cand_omar_id],
                "acces_evaluateurs_revoques": 2,
            },
            "created_at": HISTORICAL_CAMPAIGN_DT + timedelta(days=19),
        },
    )
    for ev in historical_audit_events:
        _ensure_audit_event(
            session,
            action=ev["action"],
            entity_type=ev["entity_type"],
            entity_id=ev["entity_id"],
            actor=ev["actor"],
            old_status=ev.get("old_status"),
            new_status=ev.get("new_status"),
            decision_mode=ev.get("decision_mode"),
            motif=ev.get("motif"),
            demande_id=demande_hist_id,
            offre_id=offre_hist_id,
            fiche_version_id=ev.get("fiche_version_id"),
            metadata=ev.get("metadata"),
            created_at=ev.get("created_at"),
        )

    # Trace initiale de coordination sur l'offre Data Analyst pour l'évaluateur interne Karim.
    _ensure_audit_event(
        session,
        action="entretien.planning_mardi_initialise",
        entity_type="offre",
        entity_id=offre_data_id,
        actor=actor_karim,
        new_status=OffreStatus.EN_EVALUATION.value,
        demande_id=demande_data_id,
        offre_id=offre_data_id,
        metadata={"nb_entretiens_mehdi": 5, "date": DEMO_TUESDAY.isoformat()},
    )

    session.commit()

    # -----------------------------------------------------------------------
    # 7. Indexation RAG optionnelle (`--with-rag-index`)
    # -----------------------------------------------------------------------
    rag_docs = 0
    rag_chunks = 0
    rag_exps = 0
    if with_rag_index:
        ai02_counts = _try_ai02_rag_indexing(session, storage_root)
        if ai02_counts is not None:
            rag_docs, rag_chunks, rag_exps = ai02_counts
        else:
            rag_docs, rag_chunks, rag_exps = _run_deterministic_rag_indexing(
                session,
                storage_root=storage_root,
            )

    return SeedDemoSummary(
        users={
            "nassim": nassim_id,
            "samira": samira_id,
            "ines": ines_id,
            "evaluateur_interne": karim_id,
            "karim": karim_id,
            "mehdi": mehdi_id,
            "sarah": sarah_id,
            "yasmine": yasmine_id,
            "amine": amine_id,
            "nadia": nadia_id,
            "tarek": tarek_id,
            "sonia": sonia_id,
        },
        departments={
            "Commercial": dept_comm_id,
            "Tech & Data": dept_tech_id,
            "Marketing & Communication": dept_mkt_id,
            "Ressources Humaines": dept_rh_id,
        },
        competences={
            "Analyse de données & SQL": comp_sql_id,
            "Power BI": comp_pbi_id,
            "Secteur Bancaire": comp_banque_id,
            "Python Data": comp_python_id,
            "Marketing Digital": comp_mkt_id,
            "Communication Corporate": comp_comm_id,
            "Relation Client & CRM": comp_crm_id,
        },
        demandes={
            "commercial_nassim": demande_comm_id,
            "data_analyst": demande_data_id,
            "marketing_digital": demande_mkt_id,
            "communication": demande_comm_corp_id,
            "historical_s1": demande_hist_id,
        },
        fiche_versions={
            "commercial_v1": fv_comm_v1_id,
            "data_v1": fv_data_v1_id,
            "marketing_v1": fv_mkt_v1_id,
            "communication_v1": fv_corp_v1_id,
            "historical_v1": fv_hist_v1_id,
            "historical_v2": fv_hist_v2_id,
        },
        offres={
            "data_analyst": offre_data_id,
            "marketing_digital": offre_mkt_id,
            "communication": offre_comm_id,
            "historical_s1": offre_hist_id,
        },
        candidatures=candidatures_map,
        documents=documents_map,
        entretiens=entretiens_map,
        sarah_slot_token=sarah_raw_token,
        rag_indexed_documents=rag_docs,
        rag_chunks_count=rag_chunks,
        rag_experiences_count=rag_exps,
    )


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m recrutement_api.seed_demo",
        description=(
            "Charge de manière idempotente le jeu de données de démonstration Doxa "
            "(6 personas Annexe + 18 CV Data Analyst + scénarios jury)."
        ),
    )
    parser.add_argument(
        "--with-rag-index",
        action="store_true",
        help="Indexe les CV PDF dans `document_chunks` (pgvector) et `experience_extraite`.",
    )
    parser.add_argument(
        "--regenerate-pdfs",
        action="store_true",
        help="Régénère de force les 21 fichiers PDF natifs dans `apps/api/fixtures/demo_cvs/`.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_cli_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    with Session(get_engine()) as session:
        summary = seed_demo(
            session,
            with_rag_index=bool(args.with_rag_index),
            regenerate_pdfs=bool(args.regenerate_pdfs),
        )

    print(
        "[seed_demo] Jeu de démonstration Annexe prêt (idempotent) :\n"
        f"  - Comptes utilisateurs : {len(set(summary.users.values()))}\n"
        f"  - Demandes / Offres    : {len(summary.demandes)} demandes, "
        f"{len(summary.offres)} offres\n"
        f"  - Candidatures / CV    : {len(summary.candidatures)} candidatures, "
        f"{len(summary.documents)} CV PDF\n"
        f"  - Entretiens planifiés : {len(summary.entretiens)} "
        f"(dont 5 mardi avec Mehdi + 1 Option B pour Sarah)\n"
        f"  - Indexation RAG       : {summary.rag_indexed_documents} docs, "
        f"{summary.rag_chunks_count} chunks, {summary.rag_experiences_count} expériences extraites"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
