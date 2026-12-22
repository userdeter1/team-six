"""Pipeline d'ingestion PDF (`pypdf`), extraction structurée et indexation hybride PostgreSQL.

Implémente le pipeline décrit dans `architecture-agentique.md` (« Conception du RAG ») et
l'issue AI-02 (#22) :
1. Extraction du texte des PDF natifs via `pypdf` (français, anglais, arabe).
2. Découpage sémantique par section du CV (`chunker.py`).
3. Extraction structurée des expériences (`extractor.py`) avec `duree_mois` calculée en Python.
4. Persistance transactionnelle et idempotente dans `document_chunks` (`pgvector` + `tsvector`
   français + métadonnées RBAC `offre_id`, `candidature_id`, `canal_source`, `section`) et
   `experience_extraite`.
5. Services `index_document(session, document_id)` et `index_all_pending_documents(session)`
   appelables directement par `seed_demo.py` (BE-10 #11).
"""

from __future__ import annotations

import importlib
import io
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Protocol

import sqlalchemy as sa
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import delete, func, text
from sqlmodel import Session

from recrutement_api.core.config import get_settings
from recrutement_api.modules.assistant.rag.chunker import (
    DEFAULT_MAX_CHUNK_CHARS,
    DEFAULT_OVERLAP_CHARS,
    DocumentChunkDraft,
    PageText,
    chunk_cv_pages,
    normalize_cv_text,
)
from recrutement_api.modules.assistant.rag.extractor import (
    ExperienceExtractor,
    ExtractedExperience,
)
from recrutement_api.modules.assistant.rag.models import (
    EMBEDDING_DIMENSION,
    DocumentChunk,
    ExperienceExtraite,
)

logger = logging.getLogger(__name__)

MAX_PDF_SIZE_BYTES = 10 * 1024 * 1024  # 10 Mo (cf. spec.md & BE-07)
MAX_BATCH_PAGE_SIZE = 100  # Plafond de pagination imposé par CONTRIBUTING.md


class RagIngestionError(RuntimeError):
    """Erreur racine du pipeline d'ingestion documentaire RAG."""


class PdfExtractionError(RagIngestionError):
    """Erreur d'ouverture, de validation ou d'extraction texte d'un PDF."""


class DocumentNotFoundError(RagIngestionError):
    """Le document demandé n'existe pas dans le magasin documentaire."""

    def __init__(self, document_id: int) -> None:
        super().__init__(f"Document introuvable : id={document_id}.")
        self.document_id = document_id


class EmbeddingDimensionError(RagIngestionError):
    """Vecteur d'embedding invalide ou de dimension incompatible avec `pgvector`."""


class RagConfigurationError(RagIngestionError):
    """Client LLM ou embeddings non configuré pour le pipeline RAG."""


@dataclass(frozen=True, slots=True)
class DocumentRecord:
    """Métadonnées documentaires nécessaires à l'indexation (découplé de `documents/models.py`)."""

    id: int
    candidature_id: int
    offre_id: int
    canal_source: str
    nom_fichier: str
    chemin_stockage: str
    mime: str = "application/pdf"
    doc_type: str = "cv"
    raw_bytes: bytes | None = None
    texte_extrait: str | None = None


class DocumentStorePort(Protocol):
    """Port d'accès aux documents (DIP : zéro import de `modules/documents/models.py`)."""

    def get_document(self, session: Session, document_id: int) -> DocumentRecord | None: ...

    def list_pending_document_ids(
        self,
        session: Session,
        *,
        limit: int = MAX_BATCH_PAGE_SIZE,
    ) -> list[int]: ...

    def mark_indexed(
        self,
        session: Session,
        document_id: int,
        *,
        texte_extrait: str,
        indexe_le: datetime,
    ) -> None: ...


class TextEmbedder(Protocol):
    """Interface compatible directement avec `langchain_core.embeddings.Embeddings`."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...


@dataclass(frozen=True, slots=True)
class IndexingResult:
    """Résumé structuré de l'indexation d'un document."""

    document_id: int
    candidature_id: int
    offre_id: int
    canal_source: str
    pages_count: int
    chunks_count: int
    experiences_count: int
    indexed_at: datetime


@dataclass(frozen=True, slots=True)
class BatchFailure:
    """Échec isolé d'un document lors d'un traitement par lot."""

    document_id: int
    error: str


@dataclass(frozen=True, slots=True)
class BatchIndexingResult:
    """Résumé de l'indexation par lot `index_all_pending_documents`."""

    indexed: list[IndexingResult] = field(default_factory=list)
    failed: list[BatchFailure] = field(default_factory=list)

    @property
    def total_attempted(self) -> int:
        return len(self.indexed) + len(self.failed)


class SqlDocumentStore:
    """Adaptateur SQL par défaut vers les tables `documents` et `candidatures` (BE-06 / BE-07)."""

    def get_document(self, session: Session, document_id: int) -> DocumentRecord | None:
        query = text(
            """
            SELECT
                d.id,
                d.candidature_id,
                c.offre_id,
                COALESCE(c.canal_source, 'INCONNU') AS canal_source,
                d.nom_fichier,
                d.chemin_stockage,
                COALESCE(d.mime, 'application/pdf') AS mime,
                COALESCE(d.type, 'cv') AS doc_type,
                d.texte_extrait
            FROM documents d
            JOIN candidatures c ON c.id = d.candidature_id
            WHERE d.id = :document_id
            """
        )
        row = session.connection().execute(query, {"document_id": document_id}).mappings().first()
        if row is None:
            return None
        return DocumentRecord(
            id=int(row["id"]),
            candidature_id=int(row["candidature_id"]),
            offre_id=int(row["offre_id"]),
            canal_source=str(row["canal_source"]),
            nom_fichier=str(row["nom_fichier"]),
            chemin_stockage=str(row["chemin_stockage"]),
            mime=str(row["mime"]),
            doc_type=str(row["doc_type"]),
            texte_extrait=str(row["texte_extrait"]) if row["texte_extrait"] is not None else None,
        )

    def list_pending_document_ids(
        self,
        session: Session,
        *,
        limit: int = MAX_BATCH_PAGE_SIZE,
    ) -> list[int]:
        bounded_limit = max(1, min(limit, MAX_BATCH_PAGE_SIZE))
        query = text(
            """
            SELECT d.id
            FROM documents d
            WHERE d.indexe_le IS NULL
            ORDER BY d.id ASC
            LIMIT :limit
            """
        )
        rows = session.connection().execute(query, {"limit": bounded_limit}).scalars().all()
        return [int(doc_id) for doc_id in rows]

    def mark_indexed(
        self,
        session: Session,
        document_id: int,
        *,
        texte_extrait: str,
        indexe_le: datetime,
    ) -> None:
        query = text(
            """
            UPDATE documents
            SET texte_extrait = :texte_extrait,
                indexe_le = :indexe_le
            WHERE id = :document_id
            """
        )
        session.connection().execute(
            query,
            {
                "texte_extrait": texte_extrait,
                "indexe_le": indexe_le,
                "document_id": document_id,
            },
        )


def extract_pdf_pages(
    source: Path | bytes,
    *,
    max_bytes: int = MAX_PDF_SIZE_BYTES,
) -> list[PageText]:
    """Extrait le texte page par page d'un PDF natif avec `pypdf` (FR, EN, AR).

    Vérifie la taille maximale (10 Mo), rejette les PDF chiffrés ou corrompus et normalise
    Unicode/RTL sur chaque page.
    """
    raw_bytes: bytes
    if isinstance(source, Path):
        if not source.is_file():
            raise PdfExtractionError(f"Fichier PDF introuvable : {source}")
        file_size = source.stat().st_size
        if file_size > max_bytes:
            raise PdfExtractionError(
                f"PDF trop volumineux ({file_size} octets > limite {max_bytes} octets)."
            )
        raw_bytes = source.read_bytes()
    else:
        if len(source) > max_bytes:
            raise PdfExtractionError(
                f"PDF trop volumineux ({len(source)} octets > limite {max_bytes} octets)."
            )
        raw_bytes = source

    if not raw_bytes:
        raise PdfExtractionError("Le contenu PDF est vide.")

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except (PdfReadError, ValueError, OSError) as exc:
        raise PdfExtractionError(f"Impossible de lire le fichier PDF : {exc}") from exc

    if reader.is_encrypted:
        raise PdfExtractionError("Le fichier PDF est chiffré et ne peut pas être indexé.")

    pages: list[PageText] = []
    for idx, page in enumerate(reader.pages, start=1):
        try:
            raw_page_text = page.extract_text() or ""
        except Exception as exc:
            raise PdfExtractionError(
                f"Échec de l'extraction de la page {idx} du PDF : {exc}"
            ) from exc
        cleaned = normalize_cv_text(raw_page_text)
        if cleaned:
            pages.append(PageText(page_number=idx, text=cleaned))

    if not pages:
        raise PdfExtractionError(
            "Aucun texte extractible dans le PDF (document vide ou scanné sans couche texte)."
        )

    return pages


def _resolve_document_pages(
    document: DocumentRecord,
    *,
    base_storage_dir: Path | None = None,
) -> list[PageText]:
    """Charge et extrait les pages texte d'un `DocumentRecord`."""
    is_pdf = "pdf" in document.mime.lower() or document.nom_fichier.lower().endswith(".pdf")

    if is_pdf:
        if document.raw_bytes is not None:
            return extract_pdf_pages(document.raw_bytes)
        file_path = Path(document.chemin_stockage)
        storage_root = (
            base_storage_dir
            if base_storage_dir is not None
            else get_settings().document_storage_path
        )
        if not file_path.is_absolute():
            # Support transparent RustFS S3 + repli disque local
            try:
                from recrutement_api.modules.documents.storage import read_document_bytes

                raw_from_storage = read_document_bytes(storage_root, document.chemin_stockage)
                if raw_from_storage is not None:
                    return extract_pdf_pages(raw_from_storage)
            except Exception:
                logger.debug(
                    "Lecture RustFS/storage échouée pour %s, repli chemin local",
                    document.chemin_stockage,
                    exc_info=True,
                )
            file_path = storage_root / file_path
        return extract_pdf_pages(file_path)

    if document.texte_extrait is not None:
        cleaned = normalize_cv_text(document.texte_extrait)
        if cleaned:
            return [PageText(page_number=1, text=cleaned)]

    raise PdfExtractionError(
        f"Format de document non pris en charge pour l'extraction ({document.mime})."
    )


def _validate_embeddings(
    vectors: Sequence[Sequence[float]],
    *,
    expected_count: int,
    expected_dim: int = EMBEDDING_DIMENSION,
) -> list[list[float]]:
    """Valide le nombre de vecteurs, la dimension et la finitude des flottants."""
    if len(vectors) != expected_count:
        raise EmbeddingDimensionError(
            f"Nombre de vecteurs d'embedding invalide : reçu {len(vectors)}, "
            f"attendu {expected_count}."
        )
    validated: list[list[float]] = []
    for idx, vec in enumerate(vectors):
        if len(vec) != expected_dim:
            raise EmbeddingDimensionError(
                f"Dimension d'embedding invalide au chunk {idx} : reçu {len(vec)}, "
                f"attendu {expected_dim}."
            )
        floats = [float(v) for v in vec]
        if any(not math.isfinite(v) for v in floats):
            raise EmbeddingDimensionError(
                f"Valeur non finie (NaN/Inf) détectée dans l'embedding du chunk {idx}."
            )
        validated.append(floats)
    return validated


def _resolve_default_embedder() -> TextEmbedder:
    """Résout le client d'embeddings centralisé de AI-01 (`assistant/llm.py`) si disponible."""
    try:
        llm_module: Any = importlib.import_module("recrutement_api.modules.assistant.llm")
    except ModuleNotFoundError as exc:
        raise RagConfigurationError(
            "Aucun embedder fourni et `recrutement_api.modules.assistant.llm` n'est pas encore "
            "disponible. Passez `embedder=` ou fusionnez AI-01 (#21)."
        ) from exc

    factory = getattr(llm_module, "get_embeddings", None)
    if not callable(factory):
        raise RagConfigurationError(
            "`recrutement_api.modules.assistant.llm.get_embeddings` est introuvable."
        )
    embedder: TextEmbedder = factory()
    return embedder


def _resolve_default_extractor() -> ExperienceExtractor:
    """Résout le LLM léger (`tier='fast'`) de AI-01 (`assistant/llm.py`) si disponible."""
    try:
        llm_module: Any = importlib.import_module("recrutement_api.modules.assistant.llm")
    except ModuleNotFoundError as exc:
        raise RagConfigurationError(
            "Aucun extractor fourni et `recrutement_api.modules.assistant.llm` n'est pas encore "
            "disponible. Passez `extractor=` ou fusionnez AI-01 (#21)."
        ) from exc

    factory = getattr(llm_module, "get_llm", None)
    if not callable(factory):
        raise RagConfigurationError(
            "`recrutement_api.modules.assistant.llm.get_llm` est introuvable."
        )
    return ExperienceExtractor(factory(tier="fast"))


def _persist_chunks_and_experiences(
    session: Session,
    *,
    document: DocumentRecord,
    chunks: Sequence[DocumentChunkDraft],
    embeddings: Sequence[list[float]],
    experiences: Sequence[ExtractedExperience],
    full_text: str,
    indexed_at: datetime,
    document_store: DocumentStorePort,
) -> None:
    """Persiste de manière atomique et idempotente les chunks et expériences extraites."""
    # Suppression préalable par `document_id` pour garantir l'idempotence (zéro doublon).
    session.execute(
        delete(ExperienceExtraite).where(
            sa.column("document_id") == document.id,
        )
    )
    session.execute(
        delete(DocumentChunk).where(
            sa.column("document_id") == document.id,
        )
    )

    chunk_id_by_index: dict[int, int] = {}
    for draft, vector in zip(chunks, embeddings, strict=True):
        insert_chunk = (
            sa.insert(DocumentChunk)
            .values(
                document_id=document.id,
                offre_id=document.offre_id,
                candidature_id=document.candidature_id,
                canal_source=document.canal_source,
                section=draft.section,
                chunk_index=draft.chunk_index,
                page_start=draft.page_start,
                page_end=draft.page_end,
                contenu=draft.contenu,
                embedding=vector,
                tsv=func.to_tsvector("french", draft.contenu),
                created_at=indexed_at,
            )
            .returning(sa.column("id", sa.BigInteger))
        )
        inserted_id = session.execute(insert_chunk).scalar_one()
        if inserted_id is None:  # pragma: no cover - garanti par bigserial
            raise RagIngestionError("Échec de récupération de l'identifiant du chunk inséré.")
        chunk_id_by_index[draft.chunk_index] = int(inserted_id)

    if experiences:
        exp_rows = [
            {
                "document_id": document.id,
                "candidature_id": document.candidature_id,
                "chunk_id": chunk_id_by_index.get(exp.chunk_index),
                "type": exp.type,
                "organisation": exp.organisation,
                "poste": exp.poste,
                "secteur": exp.secteur,
                "outils": list(exp.outils),
                "debut": exp.debut,
                "fin": exp.fin,
                "duree_mois": exp.duree_mois,
                "en_cours": exp.en_cours,
                "extrait_source": exp.extrait_source,
                "created_at": indexed_at,
            }
            for exp in experiences
        ]
        session.execute(sa.insert(ExperienceExtraite), exp_rows)

    document_store.mark_indexed(
        session,
        document.id,
        texte_extrait=full_text,
        indexe_le=indexed_at,
    )


def index_document(
    session: Session,
    document_id: int,
    *,
    document_store: DocumentStorePort | None = None,
    embedder: TextEmbedder | None = None,
    extractor: ExperienceExtractor | None = None,
    base_storage_dir: Path | None = None,
    max_chunk_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
    reference_date: date | None = None,
    auto_commit: bool = True,
    graceful_extraction_fallback: bool = False,
) -> IndexingResult:
    """Indexe (ou ré-indexe de manière idempotente) un document dans `document_chunks`.

    Étapes :
    1. Lecture des métadonnées documentaires via `document_store`.
    2. Extraction du texte PDF natif (`pypdf`) et découpage sémantique par section.
    3. Extraction structurée des expériences (`experience_extraite`, `duree_mois` en Python).
    4. Calcul des embeddings vectoriels et écriture atomique (`pgvector` + `to_tsvector('french')`).

    Si `graceful_extraction_fallback=True` (tâches de fond à l'upload), une panne transitoire du
    LLM d'extraction n'empêche pas la persistance des chunks, vecteurs `pgvector` et `tsv` FTS.
    """
    store = document_store if document_store is not None else SqlDocumentStore()
    active_embedder = embedder if embedder is not None else _resolve_default_embedder()
    active_extractor: ExperienceExtractor | None
    try:
        active_extractor = extractor if extractor is not None else _resolve_default_extractor()
    except Exception:
        if not graceful_extraction_fallback:
            raise
        logger.warning(
            "Extracteur LLM indisponible pour document_id=%s : indexation vectorielle+FTS seule.",
            document_id,
            exc_info=True,
        )
        active_extractor = None

    document = store.get_document(session, document_id)
    if document is None:
        raise DocumentNotFoundError(document_id)

    pages = _resolve_document_pages(document, base_storage_dir=base_storage_dir)
    full_text = "\n\n".join(page.text for page in pages)
    chunks = chunk_cv_pages(
        pages,
        max_chunk_chars=max_chunk_chars,
        overlap_chars=overlap_chars,
    )
    if not chunks:
        raise PdfExtractionError(f"Aucun chunk généré pour le document id={document_id}.")

    experiences: list[ExtractedExperience] = []
    if active_extractor is not None:
        try:
            experiences = active_extractor.extract_from_chunks(
                chunks, reference_date=reference_date
            )
        except Exception:
            if not graceful_extraction_fallback:
                raise
            logger.warning(
                "Extraction structurée ignorée (repli gracieux) pour document_id=%s : "
                "chunks et embeddings conservés.",
                document_id,
                exc_info=True,
            )
            experiences = []
    raw_vectors = active_embedder.embed_documents([chunk.contenu for chunk in chunks])
    validated_vectors = _validate_embeddings(
        raw_vectors,
        expected_count=len(chunks),
        expected_dim=EMBEDDING_DIMENSION,
    )

    indexed_at = datetime.now(UTC)
    with session.begin_nested():
        _persist_chunks_and_experiences(
            session,
            document=document,
            chunks=chunks,
            embeddings=validated_vectors,
            experiences=experiences,
            full_text=full_text,
            indexed_at=indexed_at,
            document_store=store,
        )

    if auto_commit:
        session.commit()

    return IndexingResult(
        document_id=document.id,
        candidature_id=document.candidature_id,
        offre_id=document.offre_id,
        canal_source=document.canal_source,
        pages_count=len(pages),
        chunks_count=len(chunks),
        experiences_count=len(experiences),
        indexed_at=indexed_at,
    )


def index_all_pending_documents(
    session: Session,
    *,
    document_store: DocumentStorePort | None = None,
    embedder: TextEmbedder | None = None,
    extractor: ExperienceExtractor | None = None,
    base_storage_dir: Path | None = None,
    batch_size: int = MAX_BATCH_PAGE_SIZE,
    max_documents: int | None = None,
    reference_date: date | None = None,
    fail_fast: bool = False,
) -> BatchIndexingResult:
    """Indexe par lots tous les documents en attente (`indexe_le IS NULL`).

    Conçu pour être appelé directement par `seed_demo.py` (BE-10 #11) ou une tâche de fond.
    """
    store = document_store if document_store is not None else SqlDocumentStore()
    active_embedder = embedder if embedder is not None else _resolve_default_embedder()
    active_extractor = extractor if extractor is not None else _resolve_default_extractor()

    bounded_batch = max(1, min(batch_size, MAX_BATCH_PAGE_SIZE))
    indexed_results: list[IndexingResult] = []
    failures: list[BatchFailure] = []
    attempted_ids: set[int] = set()

    while True:
        remaining = None if max_documents is None else max_documents - len(attempted_ids)
        if remaining is not None and remaining <= 0:
            break

        fetch_limit = bounded_batch if remaining is None else min(bounded_batch, remaining)
        pending_ids = store.list_pending_document_ids(session, limit=fetch_limit)
        unseen_ids = [doc_id for doc_id in pending_ids if doc_id not in attempted_ids]
        if not unseen_ids:
            break

        for doc_id in unseen_ids:
            attempted_ids.add(doc_id)
            try:
                result = index_document(
                    session,
                    doc_id,
                    document_store=store,
                    embedder=active_embedder,
                    extractor=active_extractor,
                    base_storage_dir=base_storage_dir,
                    reference_date=reference_date,
                    auto_commit=True,
                )
                indexed_results.append(result)
            except Exception as exc:
                session.rollback()
                logger.exception("Échec de l'indexation du document id=%s", doc_id)
                if fail_fast:
                    raise
                failures.append(BatchFailure(document_id=doc_id, error=str(exc)))

    return BatchIndexingResult(indexed=indexed_results, failed=failures)
