"""Routes HTTP du module documents (upload vérifié, métadonnées paginées, streaming ABAC).

Exposition sans préfixe unique afin de servir sous `/api` :
- `POST /api/candidatures/{candidature_id}/documents`
- `GET  /api/candidatures/{candidature_id}/documents`
- `GET  /api/documents/{document_id}/download`
"""

import logging
from pathlib import Path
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
from fastapi.responses import StreamingResponse
from sqlmodel import Session

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.db import SessionDep, get_engine
from recrutement_api.core.rate_limit import rate_limit
from recrutement_api.modules.auth import AuthenticatedUser, CurrentUserDep, UserRole, require_roles
from recrutement_api.modules.documents import service
from recrutement_api.modules.documents.errors import DocumentError, DocumentTooLargeError
from recrutement_api.modules.documents.models import MAX_DOCUMENT_SIZE_BYTES, DocumentType
from recrutement_api.modules.documents.ports import (
    EvaluatorAssignmentPort,
    get_evaluator_assignment_port,
)
from recrutement_api.modules.documents.schemas import DocumentListRead, DocumentRead
from recrutement_api.modules.documents.storage import (
    build_content_disposition,
    iter_document_chunks,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["documents"])

AssignmentPortDep = Annotated[EvaluatorAssignmentPort, Depends(get_evaluator_assignment_port)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
ReindexUserDep = Annotated[
    AuthenticatedUser,
    Depends(require_roles(UserRole.RECRUTEUR, UserRole.DRH, UserRole.ADMIN)),
]


def index_document_background(document_id: int, storage_root: Path) -> None:
    """Indexe automatiquement un CV PDF dans le RAG (`document_chunks` + `experience_extraite`)."""
    try:
        from recrutement_api.modules.assistant.rag.ingestion import index_document

        with Session(get_engine()) as bg_session:
            result = index_document(
                bg_session,
                document_id,
                base_storage_dir=storage_root,
                graceful_extraction_fallback=True,
            )
            logger.info(
                "Auto-indexation RAG réussie pour document_id=%s (%d chunks, %d expériences)",
                document_id,
                result.chunks_count,
                result.experiences_count,
            )
    except Exception:
        logger.warning(
            "Auto-indexation RAG différée/échouée pour document_id=%s",
            document_id,
            exc_info=True,
        )


_UPLOAD_READ_CHUNK_BYTES = 64 * 1024


def _raise_http(exc: DocumentError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={
            "error": exc.message,
            "code": exc.code,
            "champ": exc.field,
        },
    )


async def _read_bounded_upload(upload: UploadFile) -> bytes:
    """Lit le flux téléversé par blocs en rejetant immédiatement tout dépassement des 10 Mo."""
    buffer = bytearray()
    while True:
        chunk = await upload.read(_UPLOAD_READ_CHUNK_BYTES)
        if not chunk:
            break
        if len(buffer) + len(chunk) > MAX_DOCUMENT_SIZE_BYTES:
            raise DocumentTooLargeError()
        buffer.extend(chunk)
    return bytes(buffer)


@router.post(
    "/candidatures/{candidature_id}/documents",
    response_model=DocumentRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("document_upload", max_requests=30, window_seconds=60))],
    summary="Téléverse une pièce (MIME réel, <= 10 Mo, stockage UUID privé + auto-RAG PDF)",
)
async def upload_candidature_document(
    candidature_id: int,
    background_tasks: BackgroundTasks,
    session: SessionDep,
    current_user: CurrentUserDep,
    settings: SettingsDep,
    assignment_port: AssignmentPortDep,
    file: Annotated[UploadFile, File(...)],
    type: Annotated[DocumentType, Form()] = DocumentType.CV,
) -> DocumentRead:
    try:
        content = await _read_bounded_upload(file)
        created = service.upload_document(
            session,
            current_user,
            candidature_id,
            doc_type=type,
            raw_filename=file.filename,
            content=content,
            storage_root=settings.document_storage_path,
            assignment_port=assignment_port,
        )
        if created.mime.value == "application/pdf" and settings.app_env != "test":
            background_tasks.add_task(
                index_document_background,
                created.id,
                settings.document_storage_path,
            )
        return created
    except DocumentError as exc:
        raise _raise_http(exc) from exc
    finally:
        await file.close()


@router.post(
    "/documents/{document_id}/reindex",
    response_model=DocumentRead,
    summary="Déclenche manuellement la ré-indexation RAG d'un document PDF",
)
def reindex_document(
    document_id: int,
    session: SessionDep,
    current_user: ReindexUserDep,
    settings: SettingsDep,
    assignment_port: AssignmentPortDep,
) -> DocumentRead:
    try:
        service.prepare_document_download(
            session,
            current_user,
            document_id,
            storage_root=settings.document_storage_path,
            assignment_port=assignment_port,
        )
    except DocumentError as exc:
        raise _raise_http(exc) from exc

    from recrutement_api.modules.assistant.rag.ingestion import index_document

    index_document(session, document_id, base_storage_dir=settings.document_storage_path)
    refreshed = service.get_document_metadata(session, document_id)
    if refreshed is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document introuvable.")
    return refreshed


@router.get(
    "/candidatures/{candidature_id}/documents",
    response_model=DocumentListRead,
    summary="Liste paginée des métadonnées documentaires d'une candidature (cloisonnée ABAC)",
)
def list_candidature_documents(
    candidature_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
    assignment_port: AssignmentPortDep,
    limit: Annotated[int, Query(ge=1, le=service.MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentListRead:
    try:
        return service.list_candidature_documents(
            session,
            current_user,
            candidature_id,
            limit=limit,
            offset=offset,
            assignment_port=assignment_port,
        )
    except DocumentError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/documents/{document_id}/download",
    summary="Télécharge un document en streaming sécurisé après contrôle ABAC temps réel",
    responses={
        200: {"content": {"application/octet-stream": {}}},
        403: {"description": "Accès interdit (événement `document.access_denied` tracé en audit)."},
        404: {"description": "Document introuvable."},
    },
)
def download_document(
    document_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
    settings: SettingsDep,
    assignment_port: AssignmentPortDep,
) -> StreamingResponse:
    try:
        payload = service.prepare_document_download(
            session,
            current_user,
            document_id,
            storage_root=settings.document_storage_path,
            assignment_port=assignment_port,
        )
    except DocumentError as exc:
        raise _raise_http(exc) from exc

    headers = {
        "Content-Disposition": build_content_disposition(payload.nom_fichier),
        "Content-Length": str(payload.taille_octets),
        "Cache-Control": "no-store, private",
        "Pragma": "no-cache",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
    }
    return StreamingResponse(
        iter_document_chunks(payload.storage_root, payload.storage_key),
        media_type=payload.mime.value,
        headers=headers,
    )
