"""Stockage sécurisé des pièces jointes : vérification MIME par contenu réel & stockage UUID.

Garanties de sécurité :
- Aucun client-supplied `Content-Type` ni extension de fichier n'est jamais cru.
- Vérification stricte des magic bytes ET de la structure interne (PDF, DOCX ZIP, PNG, JPEG).
- Protection anti zip-bomb et anti path-traversal sur les archives DOCX.
- Nom de stockage exclusivement généré à partir d'un UUID v4 dans un répertoire privé hors webroot.
- Écriture atomique (fichier temporaire + `os.replace`) et vérification `is_relative_to`.
"""

import hashlib
import io
import logging
import os
import re
import tempfile
import unicodedata
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.modules.documents.errors import (
    DocumentNotFoundError,
    DocumentTooLargeError,
    DocumentUnsupportedMediaTypeError,
    DocumentValidationError,
)
from recrutement_api.modules.documents.models import (
    MAX_DOCUMENT_SIZE_BYTES,
    DocumentMime,
    DocumentType,
)
from recrutement_api.modules.documents.rustfs import RustFsClient, RustFsConfig

logger = logging.getLogger(__name__)

_PDF_HEADER_RE = re.compile(rb"^%PDF-[12]\.\d")
_PDF_ACTIVE_THREAT_RE = re.compile(
    rb"/(?:JavaScript|JS|Launch|SubmitForm|ImportData|RichMedia|XFA|EmbeddedFile)\b",
    re.IGNORECASE,
)
_IMAGE_POLYGLOT_RE = re.compile(rb"<script\b|<svg\b|<\?php\b|<!doctype\s+html", re.IGNORECASE)
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_JPEG_SIGNATURE = b"\xff\xd8\xff"
_ZIP_LOCAL_HEADER = b"PK\x03\x04"
MAX_PHOTO_SIZE_BYTES = 5 * 1024 * 1024  # 5 Mo max pour une photo de profil

ALLOWED_MIMES_BY_DOC_TYPE: dict[DocumentType, frozenset[DocumentMime]] = {
    DocumentType.PHOTO: frozenset({DocumentMime.PNG, DocumentMime.JPEG}),
    DocumentType.CV: frozenset({DocumentMime.PDF, DocumentMime.DOCX}),
    DocumentType.LETTRE: frozenset({DocumentMime.PDF, DocumentMime.DOCX}),
    DocumentType.DIPLOME: frozenset(
        {DocumentMime.PDF, DocumentMime.DOCX, DocumentMime.PNG, DocumentMime.JPEG}
    ),
    DocumentType.CERTIFICAT: frozenset(
        {DocumentMime.PDF, DocumentMime.DOCX, DocumentMime.PNG, DocumentMime.JPEG}
    ),
    DocumentType.AUTRE: frozenset(
        {DocumentMime.PDF, DocumentMime.DOCX, DocumentMime.PNG, DocumentMime.JPEG}
    ),
}

# Bornes défensives anti zip-bomb pour les archives DOCX (OOXML).
_DOCX_MAX_ENTRIES = 500
_DOCX_MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MiB
_DOCX_REQUIRED_MEMBERS = frozenset({"[Content_Types].xml", "word/document.xml"})

_MIME_EXTENSIONS: dict[DocumentMime, str] = {
    DocumentMime.PDF: ".pdf",
    DocumentMime.DOCX: ".docx",
    DocumentMime.PNG: ".png",
    DocumentMime.JPEG: ".jpg",
}

_STORAGE_KEY_RE = re.compile(r"^[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{32}\.(?:pdf|docx|png|jpg)$")
_MAX_DISPLAY_FILENAME_LENGTH = 200
_STREAM_CHUNK_SIZE = 64 * 1024


def validate_content_size(content: bytes) -> None:
    """Vérifie qu'un fichier n'est ni vide ni supérieur à 10 Mo."""
    size = len(content)
    if size == 0:
        raise DocumentValidationError(
            "Le fichier téléversé est vide.",
            code="DOCUMENT_EMPTY",
            field="file",
        )
    if size > MAX_DOCUMENT_SIZE_BYTES:
        raise DocumentTooLargeError()


def _is_valid_docx(content: bytes) -> bool:
    """Vérifie qu'un flux ZIP correspond bien à un document OOXML Word sûr."""
    if not content.startswith(_ZIP_LOCAL_HEADER):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            infos = archive.infolist()
            if not infos or len(infos) > _DOCX_MAX_ENTRIES:
                return False

            total_uncompressed = 0
            member_names: set[str] = set()
            for info in infos:
                normalized_name = info.filename.replace("\\", "/")
                if normalized_name.startswith("/") or ".." in normalized_name.split("/"):
                    return False
                total_uncompressed += info.file_size
                if total_uncompressed > _DOCX_MAX_UNCOMPRESSED_BYTES:
                    return False
                member_names.add(normalized_name)

            return _DOCX_REQUIRED_MEMBERS.issubset(member_names)
    except (zipfile.BadZipFile, OSError, ValueError):
        return False


def _scan_pdf_for_active_threats(content: bytes) -> None:
    """Rejette les PDF contenant du contenu actif dangereux (JS, Launch, XFA, EmbeddedFile)."""
    match = _PDF_ACTIVE_THREAT_RE.search(content)
    if match is not None:
        raise DocumentValidationError(
            "Le PDF contient du contenu actif interdit (scripts ou pièces embarquées). "
            "Exportez un PDF standard sans script puis réessayez.",
            code="DOCUMENT_UNSAFE_CONTENT",
            field="file",
        )


def _scan_image_for_polyglot(content: bytes) -> None:
    """Rejette les images embarquant des balises HTML/SVG/PHP (polyglottes XSS/RCE)."""
    if _IMAGE_POLYGLOT_RE.search(content):
        raise DocumentValidationError(
            "Le fichier image contient un contenu non autorisé et a été bloqué par sécurité.",
            code="DOCUMENT_UNSAFE_CONTENT",
            field="file",
        )


def validate_mime_for_document_type(
    doc_type: DocumentType,
    mime: DocumentMime,
    size_bytes: int,
) -> None:
    """Garantit la cohérence stricte entre le type de pièce déclaré et le MIME réel vérifié."""
    allowed = ALLOWED_MIMES_BY_DOC_TYPE.get(doc_type, frozenset())
    if mime not in allowed:
        if doc_type == DocumentType.PHOTO:
            raise DocumentValidationError(
                "Une photo doit être au format PNG ou JPEG uniquement.",
                code="DOCUMENT_TYPE_MIME_MISMATCH",
                field="photo",
            )
        raise DocumentValidationError(
            f"Le format {mime.value} n'est pas autorisé pour une pièce de type '{doc_type.value}'.",
            code="DOCUMENT_TYPE_MIME_MISMATCH",
            field="file",
        )
    if doc_type == DocumentType.PHOTO and size_bytes > MAX_PHOTO_SIZE_BYTES:
        raise DocumentTooLargeError("La photo ne doit pas dépasser 5 Mo.")


def detect_verified_mime(content: bytes) -> DocumentMime:
    """Détermine le type MIME réel à partir des octets et bloque les charges actives/polyglottes."""
    validate_content_size(content)

    if _PDF_HEADER_RE.match(content[:16]):
        _scan_pdf_for_active_threats(content)
        return DocumentMime.PDF

    if content.startswith(_ZIP_LOCAL_HEADER) and _is_valid_docx(content):
        return DocumentMime.DOCX

    if len(content) >= 24 and content.startswith(_PNG_SIGNATURE) and content[12:16] == b"IHDR":
        _scan_image_for_polyglot(content)
        return DocumentMime.PNG

    if len(content) >= 12 and content.startswith(_JPEG_SIGNATURE):
        _scan_image_for_polyglot(content)
        return DocumentMime.JPEG

    raise DocumentUnsupportedMediaTypeError()


def compute_sha256(content: bytes) -> str:
    """Calcule l'empreinte SHA-256 hexadécimale (64 caractères minuscules) du contenu brut."""
    return hashlib.sha256(content).hexdigest()


def sanitize_display_filename(raw_filename: str | None, *, mime: DocumentMime) -> str:
    """Nettoie le nom d'origine pour affichage uniquement (jamais utilisé sur le disque)."""
    ext = _MIME_EXTENSIONS[mime]
    if not raw_filename:
        return f"document{ext}"

    # Retire toute composante de répertoire POSIX ou Windows.
    leaf = raw_filename.replace("\\", "/").split("/")[-1]
    # Supprime les caractères de contrôle, guillemets et retours chariot (header injection).
    cleaned = "".join(ch for ch in leaf if ch.isprintable() and ch not in {'"', ";", "\r", "\n"})
    cleaned = cleaned.strip().strip(".")
    if not cleaned:
        return f"document{ext}"

    if len(cleaned) > _MAX_DISPLAY_FILENAME_LENGTH:
        stem, dot, suffix = cleaned.rpartition(".")
        if dot and 0 < len(suffix) <= 10:
            max_stem = _MAX_DISPLAY_FILENAME_LENGTH - len(suffix) - 1
            cleaned = f"{stem[:max_stem]}.{suffix}"
        else:
            cleaned = cleaned[:_MAX_DISPLAY_FILENAME_LENGTH]

    return cleaned


def generate_storage_key(mime: DocumentMime) -> str:
    """Génère une clé de stockage UUID v4 shardée (`ab/cd/<uuid>.ext`) sans donnée utilisateur."""
    token = uuid.uuid4().hex
    ext = _MIME_EXTENSIONS[mime]
    return f"{token[:2]}/{token[2:4]}/{token}{ext}"


def resolve_storage_path(storage_root: Path, storage_key: str) -> Path:
    """Résout le chemin absolu d'une clé de stockage avec protection stricte anti path-traversal."""
    if not _STORAGE_KEY_RE.fullmatch(storage_key):
        raise DocumentNotFoundError("Emplacement de stockage invalide.", code="INVALID_STORAGE_KEY")

    root_resolved = storage_root.expanduser().resolve()
    candidate = (root_resolved / storage_key).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise DocumentNotFoundError("Emplacement de stockage invalide.", code="INVALID_STORAGE_KEY")
    return candidate


_MIME_BY_EXTENSION: dict[str, str] = {
    ".pdf": DocumentMime.PDF.value,
    ".docx": DocumentMime.DOCX.value,
    ".png": DocumentMime.PNG.value,
    ".jpg": DocumentMime.JPEG.value,
}


def _resolve_rustfs_client(settings: Settings | None = None) -> RustFsClient | None:
    """Retourne un client RustFS S3 actif si `OBJECT_STORAGE_BACKEND=rustfs`, sinon `None`."""
    active = settings or get_settings()
    if active.object_storage_backend != "rustfs":
        return None
    return RustFsClient(
        RustFsConfig(
            endpoint_url=active.rustfs_endpoint_url,
            access_key=active.rustfs_access_key,
            secret_key=active.rustfs_secret_key,
            bucket=active.rustfs_bucket,
            region=active.rustfs_region,
            timeout_seconds=active.rustfs_timeout_seconds,
        )
    )


def write_document_bytes(
    storage_root: Path,
    storage_key: str,
    content: bytes,
    *,
    mime: DocumentMime | None = None,
) -> Path:
    """Écrit le fichier dans RustFS S3 (si activé) ou atomiquement sur le stockage local privé."""
    target = resolve_storage_path(storage_root, storage_key)
    rustfs = _resolve_rustfs_client()
    if rustfs is not None:
        ext = "." + storage_key.rsplit(".", 1)[-1].lower()
        content_type = (
            mime.value
            if mime is not None
            else _MIME_BY_EXTENSION.get(ext, "application/octet-stream")
        )
        rustfs.put_object(storage_key, content, content_type=content_type)
        return target

    target.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(prefix=".upload-", suffix=".tmp", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return target


def get_document_stored_size(storage_root: Path, storage_key: str) -> int | None:
    """Vérifie la présence physique du fichier (RustFS S3 puis repli disque local)."""
    target = resolve_storage_path(storage_root, storage_key)
    rustfs = _resolve_rustfs_client()
    if rustfs is not None:
        remote_size = rustfs.head_object(storage_key)
        if remote_size is not None:
            return remote_size
    if target.is_file():
        return target.stat().st_size
    return None


def read_document_bytes(storage_root: Path, storage_key: str) -> bytes | None:
    """Lit les octets bruts d'un document depuis RustFS S3 (ou repli disque local)."""
    target = resolve_storage_path(storage_root, storage_key)
    rustfs = _resolve_rustfs_client()
    if rustfs is not None:
        raw = rustfs.get_object_bytes(storage_key)
        if raw is not None:
            return raw
    if target.is_file():
        return target.read_bytes()
    return None


def delete_document_file(storage_root: Path, storage_key: str) -> None:
    """Supprime un fichier physique (RustFS S3 + local éventuel), sans lever si absent."""
    try:
        target = resolve_storage_path(storage_root, storage_key)
    except DocumentNotFoundError:
        return
    rustfs = _resolve_rustfs_client()
    if rustfs is not None:
        rustfs.delete_object(storage_key)
    target.unlink(missing_ok=True)


def iter_document_chunks(
    storage_root: Path,
    storage_key: str,
    *,
    chunk_size: int = _STREAM_CHUNK_SIZE,
) -> Iterator[bytes]:
    """Diffuse le fichier par blocs bornés depuis RustFS S3 ou le disque local."""
    target = resolve_storage_path(storage_root, storage_key)
    rustfs = _resolve_rustfs_client()
    if rustfs is not None and rustfs.head_object(storage_key) is not None:
        yield from rustfs.iter_object_chunks(storage_key, chunk_size=chunk_size)
        return
    yield from iter_file_chunks(target, chunk_size=chunk_size)


def iter_file_chunks(path: Path, *, chunk_size: int = _STREAM_CHUNK_SIZE) -> Iterator[bytes]:
    """Diffuse le fichier par blocs bornés afin d'éviter toute surcharge mémoire."""
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            yield chunk


def build_content_disposition(filename: str) -> str:
    """Construit un en-tête `Content-Disposition: attachment` sûr (RFC 5987 + fallback ASCII)."""
    ascii_fallback = (
        unicodedata.normalize("NFKD", filename)
        .encode("ascii", "ignore")
        .decode("ascii")
        .replace('"', "")
        .replace("\\", "")
        .strip()
    )
    if not ascii_fallback:
        ascii_fallback = "document"
    utf8_encoded = quote(filename, safe="")
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{utf8_encoded}"
