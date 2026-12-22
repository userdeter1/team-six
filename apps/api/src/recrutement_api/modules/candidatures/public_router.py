"""Routes publiques du Portail Carrières & import manuel de candidatures + CV PDF."""

from __future__ import annotations

import html
import logging
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from pydantic import BaseModel
from sqlalchemy import or_
from sqlmodel import Session, col, select

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.db import SessionDep
from recrutement_api.core.rate_limit import rate_limit
from recrutement_api.modules.auth import (
    AuthenticatedUser,
    UserRole,
    require_roles,
)
from recrutement_api.modules.auth.service import get_or_create_candidate_user
from recrutement_api.modules.candidatures import service as cand_service
from recrutement_api.modules.candidatures.models import CanalSource
from recrutement_api.modules.candidatures.ports import (
    ActorContext,
    AuditPort,
    get_audit_port,
)
from recrutement_api.modules.documents import service as doc_service
from recrutement_api.modules.documents.errors import DocumentError, DocumentTooLargeError
from recrutement_api.modules.documents.models import MAX_DOCUMENT_SIZE_BYTES, DocumentType
from recrutement_api.modules.documents.router import index_document_background
from recrutement_api.modules.documents.storage import (
    detect_verified_mime,
    validate_mime_for_document_type,
)
from recrutement_api.modules.notifications.transport import get_email_transport
from recrutement_api.modules.offres.models import Offre, OffreStatus, OffreVersion

logger = logging.getLogger(__name__)

router = APIRouter(tags=["carrieres"])
SettingsDep = Annotated[Settings, Depends(get_settings)]
AuditDep = Annotated[AuditPort, Depends(get_audit_port)]
RecruiterImportDep = Annotated[
    AuthenticatedUser,
    Depends(require_roles(UserRole.RECRUTEUR, UserRole.DRH, UserRole.ADMIN)),
]

PUBLIC_OPEN_STATUSES: tuple[str, ...] = (
    OffreStatus.OUVERTE_PRESELECTION.value,
    OffreStatus.EN_EVALUATION.value,
)
_READ_CHUNK_BYTES = 64 * 1024


class PublicOffreRead(BaseModel):
    id: int
    intitule: str
    missions: str
    lieu: str
    qualifications: str
    conditions: str
    pieces_requises: list[str]
    statut: str
    created_at: str


class PublicOffreListRead(BaseModel):
    items: list[PublicOffreRead]
    total: int


class ApplicationCreatedResponse(BaseModel):
    candidature_id: int
    offre_id: int
    document_id: int | None
    message: str


async def _read_bounded_file(upload: UploadFile) -> bytes:
    buffer = bytearray()
    while True:
        chunk = await upload.read(_READ_CHUNK_BYTES)
        if not chunk:
            break
        if len(buffer) + len(chunk) > MAX_DOCUMENT_SIZE_BYTES:
            raise DocumentTooLargeError()
        buffer.extend(chunk)
    return bytes(buffer)


def _fetch_public_offre(session: Session, offre_id: int) -> PublicOffreRead | None:
    row = session.exec(
        select(Offre, OffreVersion)
        .join(
            OffreVersion,
            (col(OffreVersion.offre_id) == col(Offre.id))
            & (col(OffreVersion.numero) == col(Offre.version_courante)),
        )
        .where(
            col(Offre.id) == offre_id,
            col(Offre.statut).in_(list(PUBLIC_OPEN_STATUSES)),
        )
    ).first()
    if row is None:
        return None
    offre, version = row
    if offre.id is None:
        return None
    return PublicOffreRead(
        id=offre.id,
        intitule=version.intitule,
        missions=version.missions,
        lieu=version.lieu,
        qualifications=version.qualifications,
        conditions=version.conditions,
        pieces_requises=list(version.pieces_requises),
        statut=offre.statut,
        created_at=offre.created_at.isoformat(),
    )


def _send_application_ack_email(
    *,
    recipient_email: str,
    prenom: str,
    offre_intitule: str,
    settings: Settings,
) -> None:
    base_url = settings.app_public_base_url.rstrip("/")
    safe_name = html.escape(prenom)
    safe_title = html.escape(offre_intitule)
    subject = f"Candidature reçue — {offre_intitule}"
    body_text = (
        f"Bonjour {prenom},\n\n"
        f"Nous avons bien reçu votre candidature pour le poste « {offre_intitule} ».\n"
        "Notre équipe recrutement va étudier votre dossier et vous tiendra informé(e) "
        "par email à chaque étape.\n\n"
        f"Portail Doxa Recrutement : {base_url}/login\n"
    )
    body_html = (
        f"<p>Bonjour {safe_name},</p>"
        f"<p>Nous avons bien reçu votre candidature pour le poste "
        f"<strong>{safe_title}</strong>.</p>"
        "<p>Notre équipe recrutement va étudier votre dossier et vous tiendra informé(e) "
        "par email à chaque étape.</p>"
    )
    try:
        get_email_transport().send_email(
            recipient_email=recipient_email,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
        )
    except Exception:
        logger.warning("Accusé de réception email non envoyé à %s", recipient_email, exc_info=True)


@router.get(
    "/public/offres",
    response_model=PublicOffreListRead,
    dependencies=[Depends(rate_limit("public_offres", max_requests=60, window_seconds=60))],
    summary="Liste publique des offres ouvertes aux candidatures (Portail Carrières)",
)
def list_public_offres(
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    lieu: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PublicOffreListRead:
    base_stmt = (
        select(Offre, OffreVersion)
        .join(
            OffreVersion,
            (col(OffreVersion.offre_id) == col(Offre.id))
            & (col(OffreVersion.numero) == col(Offre.version_courante)),
        )
        .where(col(Offre.statut).in_(list(PUBLIC_OPEN_STATUSES)))
    )
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        base_stmt = base_stmt.where(
            or_(
                col(OffreVersion.intitule).ilike(pattern),
                col(OffreVersion.missions).ilike(pattern),
                col(OffreVersion.qualifications).ilike(pattern),
            )
        )
    if lieu and lieu.strip():
        base_stmt = base_stmt.where(col(OffreVersion.lieu).ilike(f"%{lieu.strip()}%"))

    all_rows = session.exec(
        base_stmt.order_by(col(Offre.created_at).desc(), col(Offre.id).desc())
    ).all()
    total = len(all_rows)
    page_rows = all_rows[offset : offset + limit]
    items = [
        PublicOffreRead(
            id=int(offre.id),
            intitule=version.intitule,
            missions=version.missions,
            lieu=version.lieu,
            qualifications=version.qualifications,
            conditions=version.conditions,
            pieces_requises=list(version.pieces_requises),
            statut=offre.statut,
            created_at=offre.created_at.isoformat(),
        )
        for offre, version in page_rows
        if offre.id is not None
    ]
    return PublicOffreListRead(items=items, total=total)


@router.get(
    "/public/offres/{offre_id}",
    response_model=PublicOffreRead,
    summary="Détail public d'une offre ouverte (Portail Carrières)",
)
def get_public_offre(offre_id: int, session: SessionDep) -> PublicOffreRead:
    found = _fetch_public_offre(session, offre_id)
    if found is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Offre introuvable ou clôturée.",
        )
    return found


@router.post(
    "/public/offres/{offre_id}/postuler",
    response_model=ApplicationCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("public_apply", max_requests=10, window_seconds=60))],
    summary="Soumet une candidature publique avec CV PDF (auto-indexé dans le RAG)",
)
async def postuler_offre_publique(
    offre_id: int,
    background_tasks: BackgroundTasks,
    session: SessionDep,
    settings: SettingsDep,
    audit_port: AuditDep,
    nom: Annotated[str, Form(min_length=1, max_length=120)],
    prenom: Annotated[str, Form(min_length=1, max_length=120)],
    email: Annotated[str, Form(min_length=3, max_length=320)],
    cv: Annotated[UploadFile, File(...)],
    telephone: Annotated[str | None, Form(max_length=40)] = None,
    lettre: Annotated[UploadFile | None, File()] = None,
    photo: Annotated[UploadFile | None, File()] = None,
) -> ApplicationCreatedResponse:
    offre = _fetch_public_offre(session, offre_id)
    if offre is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cette offre n'est plus ouverte aux candidatures.",
        )

    try:
        cv_bytes = await _read_bounded_file(cv)
        lettre_bytes = await _read_bounded_file(lettre) if lettre is not None else None
        photo_bytes = await _read_bounded_file(photo) if photo is not None else None
        # Pré-validation sécurité AVANT toute écriture DB (zéro pollution si fichier malveillant).
        validate_mime_for_document_type(
            DocumentType.CV, detect_verified_mime(cv_bytes), len(cv_bytes)
        )
        if lettre_bytes is not None and len(lettre_bytes) > 0:
            validate_mime_for_document_type(
                DocumentType.LETTRE, detect_verified_mime(lettre_bytes), len(lettre_bytes)
            )
        if photo_bytes is not None and len(photo_bytes) > 0:
            validate_mime_for_document_type(
                DocumentType.PHOTO, detect_verified_mime(photo_bytes), len(photo_bytes)
            )
    except DocumentError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error": exc.message, "code": exc.code},
        ) from exc
    finally:
        await cv.close()
        if lettre is not None:
            await lettre.close()
        if photo is not None:
            await photo.close()

    candidate_user = get_or_create_candidate_user(
        session,
        email=email,
        nom=nom,
        prenom=prenom,
    )
    auth_candidate = AuthenticatedUser(
        id=candidate_user.id,
        email=candidate_user.email,
        nom=candidate_user.nom,
        prenom=candidate_user.prenom,
        role=UserRole.CANDIDAT,
        department_id=None,
        actif=True,
    )
    actor = ActorContext(
        user_id=candidate_user.id,
        role=UserRole.CANDIDAT.value,
        email=candidate_user.email,
    )

    try:
        candidature = cand_service.create_candidature_with_candidat(
            session,
            offre_id=offre_id,
            email=email,
            nom=nom,
            prenom=prenom,
            telephone=telephone,
            canal_source=CanalSource.PLATEFORME,
            user_id=candidate_user.id,
            actor=actor,
            audit_port=audit_port,
        )
    except cand_service.DuplicateCandidatureError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    cand_id = int(candidature.id or 0)
    try:
        cv_doc = doc_service.upload_document(
            session,
            auth_candidate,
            cand_id,
            doc_type=DocumentType.CV,
            raw_filename=cv.filename,
            content=cv_bytes,
            storage_root=settings.document_storage_path,
        )
        if lettre is not None and lettre_bytes:
            doc_service.upload_document(
                session,
                auth_candidate,
                cand_id,
                doc_type=DocumentType.LETTRE,
                raw_filename=lettre.filename,
                content=lettre_bytes,
                storage_root=settings.document_storage_path,
            )
        if photo is not None and photo_bytes:
            doc_service.upload_document(
                session,
                auth_candidate,
                cand_id,
                doc_type=DocumentType.PHOTO,
                raw_filename=photo.filename,
                content=photo_bytes,
                storage_root=settings.document_storage_path,
            )
    except DocumentError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error": exc.message, "code": exc.code},
        ) from exc

    if cv_doc.mime.value == "application/pdf" and settings.app_env != "test":
        background_tasks.add_task(
            index_document_background,
            cv_doc.id,
            settings.document_storage_path,
        )
    if settings.app_env != "test":
        background_tasks.add_task(
            _send_application_ack_email,
            recipient_email=candidate_user.email,
            prenom=candidate_user.prenom,
            offre_intitule=offre.intitule,
            settings=settings,
        )

    return ApplicationCreatedResponse(
        candidature_id=cand_id,
        offre_id=offre_id,
        document_id=cv_doc.id,
        message=f"Votre candidature pour « {offre.intitule} » a bien été enregistrée.",
    )


@router.post(
    "/offres/{offre_id}/candidatures",
    response_model=ApplicationCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ajoute manuellement une candidature (cabinet, LinkedIn, cooptation) avec CV PDF",
)
async def create_manual_candidature(
    offre_id: int,
    background_tasks: BackgroundTasks,
    session: SessionDep,
    current_user: RecruiterImportDep,
    settings: SettingsDep,
    audit_port: AuditDep,
    nom: Annotated[str, Form(min_length=1, max_length=120)],
    prenom: Annotated[str, Form(min_length=1, max_length=120)],
    email: Annotated[str, Form(min_length=3, max_length=320)],
    canal_source: Annotated[CanalSource, Form()] = CanalSource.CABINET,
    telephone: Annotated[str | None, Form(max_length=40)] = None,
    cv: Annotated[UploadFile | None, File()] = None,
) -> ApplicationCreatedResponse:
    offre = session.get(Offre, offre_id)
    if offre is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Offre introuvable.")

    cv_bytes: bytes | None = None
    cv_name: str | None = None
    if cv is not None:
        try:
            cv_bytes = await _read_bounded_file(cv)
            validate_mime_for_document_type(
                DocumentType.CV, detect_verified_mime(cv_bytes), len(cv_bytes)
            )
            cv_name = cv.filename
        except DocumentError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"error": exc.message, "code": exc.code},
            ) from exc
        finally:
            await cv.close()

    candidate_user = get_or_create_candidate_user(
        session,
        email=email,
        nom=nom,
        prenom=prenom,
    )
    actor = ActorContext(
        user_id=current_user.id,
        role=current_user.role.value,
        email=current_user.email,
    )
    try:
        candidature = cand_service.create_candidature_with_candidat(
            session,
            offre_id=offre_id,
            email=email,
            nom=nom,
            prenom=prenom,
            telephone=telephone,
            canal_source=canal_source,
            user_id=candidate_user.id,
            actor=actor,
            audit_port=audit_port,
        )
    except cand_service.DuplicateCandidatureError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    cand_id = int(candidature.id or 0)
    doc_id: int | None = None
    if cv_bytes is not None:
        try:
            cv_doc = doc_service.upload_document(
                session,
                current_user,
                cand_id,
                doc_type=DocumentType.CV,
                raw_filename=cv_name,
                content=cv_bytes,
                storage_root=settings.document_storage_path,
            )
            doc_id = cv_doc.id
            if cv_doc.mime.value == "application/pdf" and settings.app_env != "test":
                background_tasks.add_task(
                    index_document_background,
                    cv_doc.id,
                    settings.document_storage_path,
                )
        except DocumentError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"error": exc.message, "code": exc.code},
            ) from exc

    return ApplicationCreatedResponse(
        candidature_id=cand_id,
        offre_id=offre_id,
        document_id=doc_id,
        message=f"Candidature de {prenom.strip()} {nom.strip()} ajoutée avec succès.",
    )
