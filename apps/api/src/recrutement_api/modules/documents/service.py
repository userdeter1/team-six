"""Service métier & politique ABAC centralisée du module documents (BE-07 / issue #8).

Source de vérité unique pour le cloisonnement documentaire :
- `get_accessible_candidature_ids(session, user)` est partagée directement avec le pipeline
  RAG (`modules/assistant/` — A4 & A9) afin que les requêtes SQL `pgvector` appliquent
  exactement le même périmètre ABAC que l'API de téléchargement des CV.
- `check_document_access(session, user, candidature_id)` réutilise la même logique interne
  pour garantir zéro divergence entre API et RAG.
- Tout refus sur `GET /api/documents/{id}/download` écrit une trace immuable
  `document.access_denied` dans `audit_logs` et retourne `403 Forbidden` (anti-faille Mehdi).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from sqlalchemy import func
from sqlmodel import Session, col, select

from recrutement_api.modules.audit import AuditActor, record_audit_event
from recrutement_api.modules.auth import AuthenticatedUser, UserRole
from recrutement_api.modules.candidatures import (
    StatutCandidature,
    get_candidature_access_snapshot,
    list_candidature_ids_by_scope,
)
from recrutement_api.modules.demandes import list_manager_demande_ids
from recrutement_api.modules.documents.errors import (
    DocumentForbiddenError,
    DocumentNotFoundError,
)
from recrutement_api.modules.documents.models import (
    Document,
    DocumentMime,
    DocumentType,
    utcnow,
)
from recrutement_api.modules.documents.ports import (
    EvaluatorAssignmentPort,
    get_evaluator_assignment_port,
)
from recrutement_api.modules.documents.schemas import DocumentListRead, DocumentRead
from recrutement_api.modules.documents.storage import (
    compute_sha256,
    delete_document_file,
    detect_verified_mime,
    generate_storage_key,
    get_document_stored_size,
    resolve_storage_path,
    sanitize_display_filename,
    validate_mime_for_document_type,
    write_document_bytes,
)
from recrutement_api.modules.offres import get_offre_audit_context, list_active_offre_ids

MAX_PAGE_SIZE = 100

FULL_DOCUMENT_READ_ROLES: frozenset[str] = frozenset({UserRole.DRH.value, UserRole.ADMIN.value})
DOCUMENT_UPLOAD_ROLES: frozenset[str] = frozenset(
    {
        UserRole.DRH.value,
        UserRole.ADMIN.value,
        UserRole.RECRUTEUR.value,
        UserRole.CANDIDAT.value,
    }
)

# Candidatures accessibles à l'évaluateur interne (présélectionnées ou en évaluation active).
EVALUATEUR_INTERNE_ALLOWED_STATUTS: frozenset[StatutCandidature] = frozenset(
    {
        StatutCandidature.PRESELECTIONNEE,
        StatutCandidature.ENTRETIEN_PLANIFIE,
        StatutCandidature.REPORT_A_TRAITER,
        StatutCandidature.REPROGRAMME,
        StatutCandidature.EVALUEE,
    }
)

# Candidatures accessibles au manager sur ses propres demandes (présélectionnées ou en décision).
MANAGER_ALLOWED_STATUTS: frozenset[StatutCandidature] = frozenset(
    {
        StatutCandidature.PRESELECTIONNEE,
        StatutCandidature.ENTRETIEN_PLANIFIE,
        StatutCandidature.REPORT_A_TRAITER,
        StatutCandidature.REPROGRAMME,
        StatutCandidature.EVALUEE,
        StatutCandidature.EN_DECISION,
    }
)


@dataclass(frozen=True, slots=True)
class _ResolvedUser:
    user_id: int
    role: str
    email: str | None = None


@dataclass(frozen=True, slots=True)
class DocumentDownloadPayload:
    """Descripteur sécurisé pour le streaming HTTP d'un document autorisé (RustFS ou local)."""

    document_id: int
    candidature_id: int
    nom_fichier: str
    mime: DocumentMime
    taille_octets: int
    file_path: Path
    storage_root: Path
    storage_key: str


def _require_id(entity_id: int | None, label: str) -> int:
    if entity_id is None:
        raise RuntimeError(f"Identifiant manquant après persistance de '{label}'.")
    return entity_id


def _resolve_user_identity(user: Any) -> _ResolvedUser | None:
    """Normalise `AuthenticatedUser`, `AgentUserContext` ou tout objet acteur (fail-closed)."""
    if user is None:
        return None
    if getattr(user, "actif", True) is False:
        return None

    raw_id = getattr(user, "id", None)
    if raw_id is None:
        raw_id = getattr(user, "user_id", None)
    if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
        return None

    raw_role = getattr(user, "role", None)
    if raw_role is None:
        return None
    role_str = raw_role.value if isinstance(raw_role, StrEnum) else str(raw_role)
    normalized_role = role_str.strip().lower()
    if not normalized_role:
        return None

    raw_email = getattr(user, "email", None)
    email = raw_email if isinstance(raw_email, str) and raw_email.strip() else None
    return _ResolvedUser(user_id=raw_id, role=normalized_role, email=email)


def _to_audit_actor(user: AuthenticatedUser) -> AuditActor:
    return AuditActor(user_id=user.id, role=user.role.value, email=user.email)


def _to_document_read(document: Document) -> DocumentRead:
    return DocumentRead(
        id=_require_id(document.id, "documents"),
        candidature_id=document.candidature_id,
        type=DocumentType(document.type),
        nom_fichier=document.nom_fichier,
        mime=DocumentMime(document.mime),
        taille_octets=document.taille_octets,
        sha256=document.sha256,
        indexe_le=document.indexe_le,
        created_at=document.created_at,
    )


def get_document_metadata(session: Session, document_id: int) -> DocumentRead | None:
    document = session.get(Document, document_id)
    if document is None:
        return None
    return _to_document_read(document)


def _query_accessible_candidature_ids(
    session: Session,
    user: Any,
    *,
    candidature_id: int | None = None,
    assignment_port: EvaluatorAssignmentPort | None = None,
) -> list[int]:
    """Cœur unique de la matrice ABAC partagé entre API documents et RAG `pgvector`."""
    resolved = _resolve_user_identity(user)
    if resolved is None:
        return []

    role = resolved.role

    if role in FULL_DOCUMENT_READ_ROLES:
        return list_candidature_ids_by_scope(session, candidature_id=candidature_id)

    if role == UserRole.RECRUTEUR.value:
        active_offre_ids = list_active_offre_ids(session)
        return list_candidature_ids_by_scope(
            session,
            offre_ids=active_offre_ids,
            candidature_id=candidature_id,
        )

    if role == UserRole.EVALUATEUR_INTERNE.value:
        active_offre_ids = list_active_offre_ids(session)
        return list_candidature_ids_by_scope(
            session,
            offre_ids=active_offre_ids,
            statuts=EVALUATEUR_INTERNE_ALLOWED_STATUTS,
            candidature_id=candidature_id,
        )

    if role == UserRole.MANAGER.value:
        manager_demande_ids = list_manager_demande_ids(session, resolved.user_id)
        if not manager_demande_ids:
            return []
        active_offre_ids = list_active_offre_ids(session, demande_ids=manager_demande_ids)
        return list_candidature_ids_by_scope(
            session,
            offre_ids=active_offre_ids,
            statuts=MANAGER_ALLOWED_STATUTS,
            candidature_id=candidature_id,
        )

    if role == UserRole.CANDIDAT.value:
        return list_candidature_ids_by_scope(
            session,
            candidat_user_id=resolved.user_id,
            candidature_id=candidature_id,
        )

    if role == UserRole.EVALUATEUR.value:
        # Règle anti-faille Mehdi :
        # 1. evaluation_assignment.evaluator_id == user.id
        # 2. evaluation_assignment.status IN ('ASSIGNEE', 'EN_COURS')
        # 3. entretien.statut != 'ANNULE'
        # 4. offre/campagne.statut NOT IN ('CLOTUREE_RETENUE', 'CLOTUREE_SANS_SUITE', 'REFUSEE')
        #    et demande.statut != 'REFUSEE'
        port = assignment_port or get_evaluator_assignment_port()
        assigned_ids = list(
            port.list_active_candidature_ids_for_evaluator(
                session,
                resolved.user_id,
                candidature_id=candidature_id,
            )
        )
        if not assigned_ids:
            return []
        active_offre_ids = list_active_offre_ids(session)
        return list_candidature_ids_by_scope(
            session,
            offre_ids=active_offre_ids,
            candidature_ids=assigned_ids,
            candidature_id=candidature_id,
        )

    # Tout rôle inconnu échoue fermé.
    return []


def get_accessible_candidature_ids(
    session: Session,
    user: Any,
    *,
    assignment_port: EvaluatorAssignmentPort | None = None,
) -> list[int]:
    """Source de vérité ABAC unique exposée à l'API documents et au RAG (`modules/assistant/`)."""
    ids = _query_accessible_candidature_ids(
        session,
        user,
        candidature_id=None,
        assignment_port=assignment_port,
    )
    return sorted(set(ids))


def check_document_access(
    session: Session,
    user: Any,
    candidature_id: int,
    *,
    assignment_port: EvaluatorAssignmentPort | None = None,
) -> bool:
    """Vérifie en temps réel si `user` a le droit d'accéder aux pièces de `candidature_id`."""
    if candidature_id <= 0:
        return False
    allowed = _query_accessible_candidature_ids(
        session,
        user,
        candidature_id=candidature_id,
        assignment_port=assignment_port,
    )
    return candidature_id in allowed


def _resolve_audit_context(
    session: Session,
    candidature_id: int,
) -> tuple[int | None, int | None]:
    """Retourne `(demande_id, offre_id)` associés à une candidature pour enrichir `audit_logs`."""
    snapshot = get_candidature_access_snapshot(session, candidature_id)
    if snapshot is None:
        return None, None
    demande_id, _ = get_offre_audit_context(session, snapshot.offre_id)
    return demande_id, snapshot.offre_id


def _record_access_denied(
    session: Session,
    *,
    user: AuthenticatedUser,
    entity_type: str,
    entity_id: int,
    candidature_id: int,
    endpoint: str,
    reason: str,
    document_type: str | None = None,
) -> None:
    """Persiste immédiatement `document.access_denied` dans `audit_logs` avant le 403."""
    demande_id, offre_id = _resolve_audit_context(session, candidature_id)
    metadata: dict[str, Any] = {
        "candidature_id": candidature_id,
        "endpoint": endpoint,
        "reason": reason,
    }
    if document_type is not None:
        metadata["document_type"] = document_type

    record_audit_event(
        session,
        action="document.access_denied",
        entity_type=entity_type,
        entity_id=entity_id,
        actor=_to_audit_actor(user),
        demande_id=demande_id,
        offre_id=offre_id,
        motif=reason,
        metadata=metadata,
    )
    session.commit()


def upload_document(
    session: Session,
    user: AuthenticatedUser,
    candidature_id: int,
    *,
    doc_type: DocumentType,
    raw_filename: str | None,
    content: bytes,
    storage_root: Path,
    assignment_port: EvaluatorAssignmentPort | None = None,
) -> DocumentRead:
    """Valide, stocke sous nom UUID hors webroot et enregistre un document de candidature."""
    if user.role.value not in DOCUMENT_UPLOAD_ROLES:
        _record_access_denied(
            session,
            user=user,
            entity_type="candidature",
            entity_id=candidature_id,
            candidature_id=candidature_id,
            endpoint="upload",
            reason=f"Le rôle '{user.role.value}' n'est pas autorisé à téléverser un document.",
        )
        raise DocumentForbiddenError(
            "Votre rôle ne permet pas de téléverser des pièces sur cette candidature."
        )

    snapshot = get_candidature_access_snapshot(session, candidature_id)
    if snapshot is None:
        raise DocumentNotFoundError(
            f"Candidature {candidature_id} introuvable.",
            code="CANDIDATURE_NOT_FOUND",
        )

    if not check_document_access(session, user, candidature_id, assignment_port=assignment_port):
        _record_access_denied(
            session,
            user=user,
            entity_type="candidature",
            entity_id=candidature_id,
            candidature_id=candidature_id,
            endpoint="upload",
            reason="Téléversement refusé : candidature hors périmètre ABAC.",
        )
        raise DocumentForbiddenError(
            "Accès interdit : vous ne pouvez pas déposer de pièce sur cette candidature."
        )

    verified_mime = detect_verified_mime(content)
    validate_mime_for_document_type(doc_type, verified_mime, len(content))
    display_name = sanitize_display_filename(raw_filename, mime=verified_mime)
    sha256_hex = compute_sha256(content)
    storage_key = generate_storage_key(verified_mime)

    write_document_bytes(storage_root, storage_key, content, mime=verified_mime)
    try:
        demande_id, _ = get_offre_audit_context(session, snapshot.offre_id)
        doc = Document(
            candidature_id=candidature_id,
            type=doc_type.value,
            nom_fichier=display_name,
            chemin_stockage=storage_key,
            mime=verified_mime.value,
            taille_octets=len(content),
            sha256=sha256_hex,
            created_at=utcnow(),
        )
        session.add(doc)
        session.flush()
        doc_id = _require_id(doc.id, "documents")

        record_audit_event(
            session,
            action="document.uploaded",
            entity_type="document",
            entity_id=doc_id,
            actor=_to_audit_actor(user),
            demande_id=demande_id,
            offre_id=snapshot.offre_id,
            metadata={
                "candidature_id": candidature_id,
                "document_type": doc_type.value,
                "mime": verified_mime.value,
                "taille_octets": len(content),
                "sha256": sha256_hex,
            },
        )
        session.commit()
        session.refresh(doc)
        return _to_document_read(doc)
    except Exception:
        session.rollback()
        delete_document_file(storage_root, storage_key)
        raise


def list_candidature_documents(
    session: Session,
    user: AuthenticatedUser,
    candidature_id: int,
    *,
    limit: int = 50,
    offset: int = 0,
    assignment_port: EvaluatorAssignmentPort | None = None,
) -> DocumentListRead:
    """Retourne les métadonnées paginées des documents d'une candidature après contrôle ABAC."""
    bounded_limit = max(1, min(limit, MAX_PAGE_SIZE))
    bounded_offset = max(0, offset)

    snapshot = get_candidature_access_snapshot(session, candidature_id)
    if snapshot is None:
        raise DocumentNotFoundError(
            f"Candidature {candidature_id} introuvable.",
            code="CANDIDATURE_NOT_FOUND",
        )

    if not check_document_access(session, user, candidature_id, assignment_port=assignment_port):
        _record_access_denied(
            session,
            user=user,
            entity_type="candidature",
            entity_id=candidature_id,
            candidature_id=candidature_id,
            endpoint="list",
            reason="Accès à la liste des pièces refusé par la politique ABAC.",
        )
        raise DocumentForbiddenError()

    total = int(
        session.exec(
            select(func.count())
            .select_from(Document)
            .where(col(Document.candidature_id) == candidature_id)
        ).one()
    )

    rows: Sequence[Document] = session.exec(
        select(Document)
        .where(col(Document.candidature_id) == candidature_id)
        .order_by(col(Document.created_at).desc(), col(Document.id).desc())
        .offset(bounded_offset)
        .limit(bounded_limit)
    ).all()

    return DocumentListRead(
        items=[_to_document_read(row) for row in rows],
        total=total,
        limit=bounded_limit,
        offset=bounded_offset,
    )


def prepare_document_download(
    session: Session,
    user: AuthenticatedUser,
    document_id: int,
    *,
    storage_root: Path,
    assignment_port: EvaluatorAssignmentPort | None = None,
) -> DocumentDownloadPayload:
    """Contrôle l'accès ABAC en temps réel (anti-faille Mehdi) avant téléchargement sécurisé."""
    document = session.get(Document, document_id)
    if document is None:
        raise DocumentNotFoundError(f"Document {document_id} introuvable.")

    doc_id = _require_id(document.id, "documents")
    if not check_document_access(
        session,
        user,
        document.candidature_id,
        assignment_port=assignment_port,
    ):
        _record_access_denied(
            session,
            user=user,
            entity_type="document",
            entity_id=doc_id,
            candidature_id=document.candidature_id,
            endpoint="download",
            reason="Accès refusé au téléchargement du document par la politique ABAC.",
            document_type=document.type,
        )
        raise DocumentForbiddenError()

    file_path = resolve_storage_path(storage_root, document.chemin_stockage)
    stored_size = get_document_stored_size(storage_root, document.chemin_stockage)
    if stored_size is None:
        raise DocumentNotFoundError(
            "Le fichier physique associé au document est introuvable.",
            code="DOCUMENT_FILE_MISSING",
        )

    demande_id, offre_id = _resolve_audit_context(session, document.candidature_id)
    record_audit_event(
        session,
        action="document.downloaded",
        entity_type="document",
        entity_id=doc_id,
        actor=_to_audit_actor(user),
        demande_id=demande_id,
        offre_id=offre_id,
        metadata={
            "candidature_id": document.candidature_id,
            "document_type": document.type,
            "mime": document.mime,
        },
    )
    session.commit()

    return DocumentDownloadPayload(
        document_id=doc_id,
        candidature_id=document.candidature_id,
        nom_fichier=document.nom_fichier,
        mime=DocumentMime(document.mime),
        taille_octets=stored_size,
        file_path=file_path,
        storage_root=storage_root,
        storage_key=document.chemin_stockage,
    )
