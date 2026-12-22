"""Retriever SQL hybride (pgvector + FTS français + RRF) avec pré-filtrage RBAC/ABAC en amont.

Implémente la brique `search_documents` définie dans `architecture-agentique.md` (Fiche A4,
« Conception du RAG », « Ce qu'on ne prend pas ») et l'issue AI-03 (#23) :
- **Aucun retriever PGVector tout fait** : requête SQL paramétrée maison joignant
  `document_chunks` et `experience_extraite`.
- **Pré-filtrage SQL ABAC en amont** : la CTE `allowed_chunks AS MATERIALIZED` applique
  `WHERE dc.candidature_id = ANY(:allowed_ids)` **avant** toute comparaison vectorielle (`<=>`)
  ou recherche plein texte (`ts_rank_cd`), garantissant zéro fuite de données hors périmètre
  (ex. faille Mehdi sur campagne clôturée).
- **Fusion des rangs (RRF — Reciprocal Rank Fusion)** combinant la similarité cosinus `pgvector`
  et le score plein texte français `ts_rank_cd`, avec top 12 passages au maximum.
- **Distinction expérience réelle vs mention faible** : joint `experience_extraite` pour filtrer
  par `type`, `secteur`, `outil`, `duree_min` et identifier explicitement les mentions faibles
  (ex. « formation Power BI de 2 jours ») afin que A4 les écarte de manière sourcée.
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Sequence
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field
from sqlalchemy import BigInteger, Boolean, Float, Integer, Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY, BIGINT
from sqlmodel import Session

from recrutement_api.modules.assistant.rag.extractor import ExperienceType, normalize_sector
from recrutement_api.modules.assistant.rag.ingestion import (
    EmbeddingDimensionError,
    RagConfigurationError,
)
from recrutement_api.modules.assistant.rag.models import EMBEDDING_DIMENSION

DEFAULT_TOP_K = 12
MAX_TOP_K = 50
DEFAULT_RRF_K = 60
DEFAULT_MIN_VECTOR_SIMILARITY = 0.35
DEFAULT_MAX_CHUNKS_PER_CANDIDATE = 2

MatchKind = Literal["primary", "weak_mention"]


class QueryEmbedder(Protocol):
    """Interface minimale de vectorisation de requête (`langchain_core.embeddings.Embeddings`)."""

    def embed_query(self, text: str) -> list[float]: ...


class DocumentBatchEmbedder(Protocol):
    """Interface compatible avec `TextEmbedder` (`embed_documents`) utilisée en fallback."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...


EmbedderLike = QueryEmbedder | DocumentBatchEmbedder


class RequeteRAG(BaseModel):
    """Requête structurée produite par le nœud de planification `pl` de A4.

    Correspond exactement au schéma de `architecture-agentique.md` (Fiche A4) :
    `texte` + filtres structurés optionnels (`type`, `secteur`, `outil`, `duree_min`).
    """

    texte: str = Field(min_length=1)
    type: ExperienceType | None = None
    secteur: str | None = None
    outil: str | None = None
    duree_min: int | None = Field(default=None, ge=0)
    offre_id: int | None = Field(default=None, ge=1)
    candidature_id: int | None = Field(default=None, ge=1)


class PassageExperience(BaseModel):
    """Résumé d'une entrée `experience_extraite` rattachée à un passage retourné par le RAG."""

    experience_id: int
    type: ExperienceType
    organisation: str | None = None
    poste: str | None = None
    secteur: str | None = None
    outils: list[str] = Field(default_factory=list)
    duree_mois: int | None = None
    en_cours: bool = False


class Passage(BaseModel):
    """Passage documentaire sourcé retourné par `search_documents` (top 12 max)."""

    chunk_id: int
    document_id: int
    candidature_id: int
    offre_id: int
    canal_source: str
    section: str
    extrait: str
    score: float
    vector_score: float = 0.0
    fts_score: float = 0.0
    page_start: int | None = None
    page_end: int | None = None
    match_kind: MatchKind = "primary"
    experiences: list[PassageExperience] = Field(default_factory=list)


# Requête SQL hybride pgvector + FTS + RRF avec pré-filtrage ABAC matérialisé en amont.
# IMPORTANT : `allowed_chunks AS MATERIALIZED` garantit dans PostgreSQL 17 que le filtre
# `dc.candidature_id = ANY(:allowed_ids)` est exécuté AVANT le calcul vectoriel `<=>` et FTS.
_HYBRID_SEARCH_SQL = text(
    """
    WITH allowed_chunks AS MATERIALIZED (
        SELECT
            dc.id AS chunk_id,
            dc.document_id,
            dc.offre_id,
            dc.candidature_id,
            dc.canal_source,
            dc.section,
            dc.page_start,
            dc.page_end,
            dc.contenu,
            dc.embedding,
            dc.tsv
        FROM document_chunks dc
        WHERE dc.candidature_id = ANY(:allowed_ids)
          AND (
              CAST(:filter_offre_id AS bigint) IS NULL
              OR dc.offre_id = CAST(:filter_offre_id AS bigint)
          )
          AND (
              CAST(:filter_candidature_id AS bigint) IS NULL
              OR dc.candidature_id = CAST(:filter_candidature_id AS bigint)
          )
    ),
    query_terms AS (
        SELECT
            CASE
                WHEN NULLIF(BTRIM(CAST(:query_text AS text)), '') IS NULL THEN NULL::tsquery
                WHEN NULLIF(
                    plainto_tsquery('french', CAST(:query_text AS text))::text,
                    ''
                ) IS NULL
                    THEN NULL::tsquery
                ELSE CAST(
                    replace(
                        plainto_tsquery('french', CAST(:query_text AS text))::text,
                        ' & ',
                        ' | '
                    ) AS tsquery
                )
            END AS tsq
    ),
    chunk_exp AS (
        SELECT
            ac.chunk_id,
            BOOL_OR(
                ee.id IS NOT NULL
                AND (
                    CAST(:filter_type AS text) IS NULL
                    OR ee.type = CAST(:filter_type AS text)
                )
                AND (
                    CAST(:filter_secteur AS text) IS NULL
                    OR LOWER(COALESCE(ee.secteur, '')) = LOWER(CAST(:filter_secteur AS text))
                )
                AND (
                    CAST(:filter_outil AS text) IS NULL
                    OR EXISTS (
                        SELECT 1
                        FROM unnest(ee.outils) AS o(tool_name)
                        WHERE LOWER(o.tool_name) = LOWER(CAST(:filter_outil AS text))
                           OR LOWER(o.tool_name) LIKE (
                               '%' || LOWER(CAST(:filter_outil AS text)) || '%'
                           )
                    )
                )
                AND (
                    CAST(:filter_duree_min AS integer) IS NULL
                    OR COALESCE(ee.duree_mois, 0) >= CAST(:filter_duree_min AS integer)
                )
            ) AS matches_structured_strict,
            BOOL_OR(
                ee.id IS NOT NULL
                AND (
                    (
                        CAST(:filter_outil AS text) IS NOT NULL
                        AND EXISTS (
                            SELECT 1
                            FROM unnest(ee.outils) AS o(tool_name)
                            WHERE LOWER(o.tool_name) = LOWER(CAST(:filter_outil AS text))
                               OR LOWER(o.tool_name) LIKE (
                                   '%' || LOWER(CAST(:filter_outil AS text)) || '%'
                               )
                        )
                    )
                    OR (
                        CAST(:filter_secteur AS text) IS NOT NULL
                        AND LOWER(COALESCE(ee.secteur, '')) = LOWER(CAST(:filter_secteur AS text))
                    )
                )
                AND (
                    ee.type IN ('formation', 'stage', 'projet')
                    OR COALESCE(ee.duree_mois, 0) = 0
                    OR (
                        CAST(:filter_type AS text) IS NOT NULL
                        AND ee.type <> CAST(:filter_type AS text)
                    )
                    OR (
                        CAST(:filter_secteur AS text) IS NOT NULL
                        AND LOWER(COALESCE(ee.secteur, '')) <> LOWER(CAST(:filter_secteur AS text))
                    )
                    OR (
                        CAST(:filter_duree_min AS integer) IS NOT NULL
                        AND COALESCE(ee.duree_mois, 0) < CAST(:filter_duree_min AS integer)
                    )
                )
            ) AS matches_structured_weak,
            BOOL_OR(
                CAST(:filter_outil AS text) IS NOT NULL
                AND CAST(:filter_type AS text) IS NULL
                AND CAST(:filter_secteur AS text) IS NULL
                AND CAST(:filter_duree_min AS integer) IS NULL
                AND LOWER(ac.contenu) LIKE '%' || LOWER(CAST(:filter_outil AS text)) || '%'
            ) AS matches_outil_in_text
        FROM allowed_chunks ac
        LEFT JOIN experience_extraite ee
          ON ee.chunk_id = ac.chunk_id
         AND ee.candidature_id = ac.candidature_id
        GROUP BY ac.chunk_id
    ),
    scored AS (
        SELECT
            ac.chunk_id,
            ac.document_id,
            ac.offre_id,
            ac.candidature_id,
            ac.canal_source,
            ac.section,
            ac.page_start,
            ac.page_end,
            ac.contenu,
            (1.0 - (ac.embedding <=> CAST(:query_vector AS vector)))::double precision
                AS vector_score,
            CASE
                WHEN qt.tsq IS NOT NULL AND ac.tsv @@ qt.tsq
                    THEN ts_rank_cd(ac.tsv, qt.tsq)::double precision
                ELSE 0.0::double precision
            END AS fts_score,
            COALESCE(ce.matches_structured_strict, FALSE) AS matches_structured_strict,
            COALESCE(ce.matches_structured_weak, FALSE) AS matches_structured_weak,
            COALESCE(ce.matches_outil_in_text, FALSE) AS matches_outil_in_text
        FROM allowed_chunks ac
        JOIN chunk_exp ce ON ce.chunk_id = ac.chunk_id
        CROSS JOIN query_terms qt
    ),
    classified AS (
        SELECT
            s.*,
            CASE
                WHEN :has_structured_filters THEN
                    CASE
                        WHEN s.matches_structured_strict OR s.matches_outil_in_text
                            THEN 'primary'
                        WHEN :include_weak_mentions AND s.matches_structured_weak
                            THEN 'weak_mention'
                        ELSE NULL
                    END
                ELSE
                    CASE
                        WHEN s.fts_score > 0.0 OR s.vector_score >= :min_vector_similarity
                            THEN 'primary'
                        ELSE NULL
                    END
            END AS match_kind
        FROM scored s
    ),
    eligible AS (
        SELECT
            c.*,
            ROW_NUMBER() OVER (
                ORDER BY c.vector_score DESC, c.chunk_id ASC
            ) AS vec_rank,
            CASE
                WHEN c.fts_score > 0.0 THEN
                    ROW_NUMBER() OVER (
                        ORDER BY c.fts_score DESC, c.chunk_id ASC
                    )
                ELSE NULL
            END AS fts_rank
        FROM classified c
        WHERE c.match_kind IS NOT NULL
          AND (
              c.fts_score > 0.0
              OR c.vector_score >= :min_vector_similarity
              OR c.matches_structured_strict
              OR (:include_weak_mentions AND c.matches_structured_weak)
          )
    ),
    ranked_rrf AS (
        SELECT
            e.chunk_id,
            e.document_id,
            e.offre_id,
            e.candidature_id,
            e.canal_source,
            e.section,
            e.page_start,
            e.page_end,
            e.contenu,
            e.vector_score,
            e.fts_score,
            e.match_kind,
            (
                CASE
                    WHEN e.vector_score >= :min_vector_similarity
                        THEN 1.0 / (:rrf_k + e.vec_rank)
                    ELSE 0.0
                END
                + CASE
                    WHEN e.fts_rank IS NOT NULL
                        THEN 1.0 / (:rrf_k + e.fts_rank)
                    ELSE 0.0
                END
                + CASE
                    WHEN e.match_kind = 'primary'
                        THEN 1.0 / :rrf_k
                    ELSE 0.0
                END
            )::double precision AS rrf_score
        FROM eligible e
    ),
    diversified AS (
        SELECT
            r.*,
            ROW_NUMBER() OVER (
                PARTITION BY r.candidature_id, r.match_kind
                ORDER BY
                    r.rrf_score DESC,
                    r.fts_score DESC,
                    r.vector_score DESC,
                    r.chunk_id ASC
            ) AS cand_rank
        FROM ranked_rrf r
    )
    SELECT
        d.chunk_id,
        d.document_id,
        d.offre_id,
        d.candidature_id,
        d.canal_source,
        d.section,
        d.page_start,
        d.page_end,
        d.contenu,
        d.vector_score,
        d.fts_score,
        d.match_kind,
        d.rrf_score
    FROM diversified d
    WHERE (
        CAST(:max_chunks_per_candidate AS integer) IS NULL
        OR d.cand_rank <= CAST(:max_chunks_per_candidate AS integer)
    )
    ORDER BY
        CASE WHEN d.match_kind = 'primary' THEN 0 ELSE 1 END ASC,
        d.rrf_score DESC,
        d.fts_score DESC,
        d.vector_score DESC,
        d.chunk_id ASC
    LIMIT :limit
    """
).bindparams(
    bindparam("allowed_ids", type_=ARRAY(BIGINT)),
    bindparam("filter_offre_id", type_=BigInteger),
    bindparam("filter_candidature_id", type_=BigInteger),
    bindparam("query_text", type_=Text),
    bindparam("query_vector", type_=Text),
    bindparam("filter_type", type_=Text),
    bindparam("filter_secteur", type_=Text),
    bindparam("filter_outil", type_=Text),
    bindparam("filter_duree_min", type_=Integer),
    bindparam("has_structured_filters", type_=Boolean),
    bindparam("include_weak_mentions", type_=Boolean),
    bindparam("min_vector_similarity", type_=Float),
    bindparam("rrf_k", type_=Integer),
    bindparam("max_chunks_per_candidate", type_=Integer),
    bindparam("limit", type_=Integer),
)

_CHUNK_EXPERIENCES_SQL = text(
    """
    SELECT
        ee.id AS experience_id,
        ee.chunk_id,
        ee.type,
        ee.organisation,
        ee.poste,
        ee.secteur,
        ee.outils,
        ee.duree_mois,
        ee.en_cours
    FROM experience_extraite ee
    WHERE ee.chunk_id = ANY(:chunk_ids)
      AND ee.candidature_id = ANY(:allowed_ids)
    ORDER BY ee.id ASC
    """
).bindparams(
    bindparam("chunk_ids", type_=ARRAY(BIGINT)),
    bindparam("allowed_ids", type_=ARRAY(BIGINT)),
)


def _resolve_default_embedder() -> EmbedderLike:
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
    embedder: EmbedderLike = factory()
    return embedder


def _embed_query_vector(
    embedder: EmbedderLike,
    query_text: str,
    *,
    expected_dim: int = EMBEDDING_DIMENSION,
) -> list[float]:
    """Calcule et valide le vecteur d'embedding d'une requête (dimension et finitude)."""
    raw_vector: Sequence[float]
    embed_query_fn = getattr(embedder, "embed_query", None)
    if callable(embed_query_fn):
        raw_vector = embed_query_fn(query_text)
    else:
        embed_docs_fn = getattr(embedder, "embed_documents", None)
        if not callable(embed_docs_fn):
            raise RagConfigurationError(
                "L'embedder fourni doit implémenter `embed_query` ou `embed_documents`."
            )
        vectors = embed_docs_fn([query_text])
        if not vectors:
            raise EmbeddingDimensionError("L'embedder n'a retourné aucun vecteur pour la requête.")
        raw_vector = vectors[0]

    if len(raw_vector) != expected_dim:
        raise EmbeddingDimensionError(
            f"Dimension du vecteur de requête invalide : reçu {len(raw_vector)}, "
            f"attendu {expected_dim}."
        )
    floats = [float(v) for v in raw_vector]
    if any(not math.isfinite(v) for v in floats):
        raise EmbeddingDimensionError("Valeur non finie (NaN/Inf) dans le vecteur de requête.")
    return floats


def _format_pgvector_literal(vector: Sequence[float]) -> str:
    """Formate un vecteur validé en littéral `pgvector` (`[v1,v2,...]`)."""
    return "[" + ",".join(f"{v:.10g}" for v in vector) + "]"


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.split()).strip()
    return cleaned or None


def _build_embedding_input(requete: RequeteRAG) -> str:
    """Construit le texte complet à vectoriser en incluant les filtres métier utiles."""
    parts = [requete.texte.strip()]
    if requete.secteur:
        parts.append(requete.secteur.strip())
    if requete.outil:
        parts.append(requete.outil.strip())
    return " ".join(part for part in parts if part)


def _fetch_chunk_experiences(
    session: Session,
    *,
    chunk_ids: Sequence[int],
    allowed_ids: Sequence[int],
) -> dict[int, list[PassageExperience]]:
    """Charge les expériences extraites rattachées aux chunks retournés (toujours filtrées ABAC)."""
    if not chunk_ids or not allowed_ids:
        return {}

    rows = (
        session.connection()
        .execute(
            _CHUNK_EXPERIENCES_SQL,
            {
                "chunk_ids": list(chunk_ids),
                "allowed_ids": list(allowed_ids),
            },
        )
        .mappings()
        .all()
    )
    by_chunk: dict[int, list[PassageExperience]] = {}
    for row in rows:
        chunk_id = int(row["chunk_id"])
        raw_outils = row["outils"] or []
        by_chunk.setdefault(chunk_id, []).append(
            PassageExperience(
                experience_id=int(row["experience_id"]),
                type=row["type"],
                organisation=str(row["organisation"]) if row["organisation"] is not None else None,
                poste=str(row["poste"]) if row["poste"] is not None else None,
                secteur=str(row["secteur"]) if row["secteur"] is not None else None,
                outils=[str(item) for item in raw_outils],
                duree_mois=int(row["duree_mois"]) if row["duree_mois"] is not None else None,
                en_cours=bool(row["en_cours"]),
            )
        )
    return by_chunk


def search_documents(
    session: Session,
    requete: RequeteRAG,
    *,
    allowed_candidature_ids: Sequence[int],
    embedder: EmbedderLike | None = None,
    limit: int = DEFAULT_TOP_K,
    rrf_k: int = DEFAULT_RRF_K,
    min_vector_similarity: float = DEFAULT_MIN_VECTOR_SIMILARITY,
    include_weak_mentions: bool = True,
    max_chunks_per_candidate: int | None = None,
) -> list[Passage]:
    """Exécute la recherche hybride (pgvector + FTS français + RRF) pré-filtrée par ABAC.

    Garanties de sécurité et de diversité :
    - Si `allowed_candidature_ids` est vide, retourne immédiatement `[]` sans exécuter de requête.
    - Si `requete.candidature_id` est hors de `allowed_candidature_ids`, retourne `[]` (un filtre
      utilisateur ou LLM ne peut jamais élargir le périmètre de droits).
    - En SQL, la CTE `allowed_chunks AS MATERIALIZED` applique `candidature_id = ANY(:allowed_ids)`
      **avant** le calcul de distance cosinus `pgvector` et le scoring `ts_rank_cd`.
    - Lorsque `max_chunks_per_candidate` est défini, plafonne en SQL le nombre de passages retenus
      par candidat afin d'éviter qu'un CV très long n'écrase les autres candidats sur 300+ CV.
    """
    if limit <= 0 or limit > MAX_TOP_K:
        raise ValueError(f"limit doit être compris entre 1 et {MAX_TOP_K}.")
    if rrf_k <= 0:
        raise ValueError("rrf_k doit être strictement positif.")
    if max_chunks_per_candidate is not None and max_chunks_per_candidate <= 0:
        raise ValueError("max_chunks_per_candidate doit être strictement positif.")

    allowed_ids = sorted({int(cid) for cid in allowed_candidature_ids})
    if not allowed_ids:
        return []

    if requete.candidature_id is not None and requete.candidature_id not in allowed_ids:
        return []

    query_text = _clean_optional_text(requete.texte)
    if query_text is None:
        return []

    filter_type = requete.type
    filter_secteur = normalize_sector(requete.secteur)
    filter_outil = _clean_optional_text(requete.outil)
    filter_duree_min = requete.duree_min

    has_structured_filters = any(
        value is not None for value in (filter_type, filter_secteur, filter_outil, filter_duree_min)
    )

    active_embedder = embedder if embedder is not None else _resolve_default_embedder()
    embedding_input = _build_embedding_input(requete)
    query_vec = _embed_query_vector(active_embedder, embedding_input)
    query_vec_literal = _format_pgvector_literal(query_vec)

    effective_min_sim = float(min_vector_similarity)
    embedder_min_sim = getattr(active_embedder, "recommended_min_similarity", None)
    if (
        min_vector_similarity == DEFAULT_MIN_VECTOR_SIMILARITY
        and isinstance(embedder_min_sim, (int, float))
        and not isinstance(embedder_min_sim, bool)
    ):
        effective_min_sim = float(embedder_min_sim)

    params: dict[str, Any] = {
        "allowed_ids": allowed_ids,
        "filter_offre_id": requete.offre_id,
        "filter_candidature_id": requete.candidature_id,
        "query_text": query_text,
        "query_vector": query_vec_literal,
        "filter_type": filter_type,
        "filter_secteur": filter_secteur,
        "filter_outil": filter_outil,
        "filter_duree_min": filter_duree_min,
        "has_structured_filters": has_structured_filters,
        "include_weak_mentions": include_weak_mentions,
        "min_vector_similarity": effective_min_sim,
        "rrf_k": int(rrf_k),
        "max_chunks_per_candidate": max_chunks_per_candidate,
        "limit": int(limit),
    }

    rows = session.connection().execute(_HYBRID_SEARCH_SQL, params).mappings().all()
    if not rows:
        return []

    chunk_ids = [int(row["chunk_id"]) for row in rows]
    experiences_by_chunk = _fetch_chunk_experiences(
        session,
        chunk_ids=chunk_ids,
        allowed_ids=allowed_ids,
    )

    passages: list[Passage] = []
    for row in rows:
        chunk_id = int(row["chunk_id"])
        raw_match_kind = str(row["match_kind"])
        match_kind: MatchKind = "weak_mention" if raw_match_kind == "weak_mention" else "primary"
        passages.append(
            Passage(
                chunk_id=chunk_id,
                document_id=int(row["document_id"]),
                candidature_id=int(row["candidature_id"]),
                offre_id=int(row["offre_id"]),
                canal_source=str(row["canal_source"]),
                section=str(row["section"]),
                extrait=str(row["contenu"]),
                score=float(row["rrf_score"]),
                vector_score=float(row["vector_score"]),
                fts_score=float(row["fts_score"]),
                page_start=int(row["page_start"]) if row["page_start"] is not None else None,
                page_end=int(row["page_end"]) if row["page_end"] is not None else None,
                match_kind=match_kind,
                experiences=experiences_by_chunk.get(chunk_id, []),
            )
        )

    return passages
