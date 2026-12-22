"""Client LLM & Embeddings centralisé du module assistant.

Règles d'architecture (architecture-agentique.md & cahier_des_charges_solution.md) :
- Deux niveaux de modèles : `fast` (routeur A0, extraction) et `smart` (agents A3/A7, synthèse A8).
- Zéro trace externe : LangSmith est explicitement désactivé au démarrage de chaque client afin
  qu'aucun CV ni aucune donnée personnelle de candidat ne quitte l'infrastructure Doxa.
"""

from __future__ import annotations

import hashlib
import itertools
import math
import os
import re
import unicodedata
from collections import Counter
from typing import Literal

from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from pydantic import SecretStr

from recrutement_api.core.config import Settings, get_settings

LLMTier = Literal["fast", "smart"]
LOCAL_HASH_EMBEDDING_DIMENSION = 1536
_LOCAL_EMBEDDING_MODELS: frozenset[str] = frozenset({"local", "local_hash", "hash"})
_TOKEN_RE = re.compile(r"[a-z0-9\u0600-\u06ff]+(?:[+#.][a-z0-9]+)*")

_STOP_WORDS: frozenset[str] = frozenset(
    {
        # Français courant (évite que les mots outils dominent la norme cosinus)
        "le",
        "la",
        "les",
        "de",
        "du",
        "des",
        "un",
        "une",
        "en",
        "et",
        "ou",
        "au",
        "aux",
        "ce",
        "cet",
        "cette",
        "ces",
        "qui",
        "que",
        "quoi",
        "dont",
        "pour",
        "par",
        "avec",
        "sans",
        "dans",
        "sur",
        "sous",
        "vers",
        "chez",
        "entre",
        "est",
        "sont",
        "ete",
        "etre",
        "avoir",
        "ont",
        "fait",
        "plus",
        "moins",
        "tres",
        "tout",
        "tous",
        "toute",
        "toutes",
        "son",
        "sa",
        "ses",
        "mon",
        "ma",
        "mes",
        "notre",
        "nos",
        "votre",
        "vos",
        "leur",
        "leurs",
        "nous",
        "vous",
        "ils",
        "elles",
        "mais",
        "donc",
        "comme",
        "afin",
        "ainsi",
        "aussi",
        "quels",
        "quelles",
        "quel",
        "quelle",
        "candidat",
        "candidats",
        # Anglais courant
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "these",
        "those",
        "are",
        "was",
        "were",
        "been",
        "have",
        "has",
        "had",
        "not",
        "but",
        "into",
        "over",
        "under",
        "about",
        "which",
        "who",
        "what",
    }
)

# Normalisation morphologique légère (FR/EN) pour rapprocher les familles de termes métier
# (ex. « banque » <-> « bancaire », « développeur » <-> « développement », « finance »).
_DOMAIN_ROOT_PREFIXES: tuple[tuple[str, str], ...] = (
    ("bancair", "banqu"),
    ("banqu", "banqu"),
    ("bank", "banqu"),
    ("developp", "developp"),
    ("develop", "developp"),
    ("analys", "analy"),
    ("analytic", "analy"),
    ("financ", "financ"),
    ("comptab", "comptab"),
    ("gestion", "gest"),
    ("informat", "informat"),
    ("architect", "archit"),
    ("ingeni", "ingeni"),
    ("engineer", "ingeni"),
    ("commerc", "commerc"),
    ("securit", "secur"),
    ("cybersec", "secur"),
    ("recrut", "recrut"),
    ("evaluat", "evalu"),
    ("juridiq", "jurid"),
    ("jurist", "jurid"),
    ("logistiq", "logist"),
    ("industr", "industr"),
    ("telecomm", "telecom"),
    ("assuranc", "assur"),
    ("reporting", "report"),
    ("dashboard", "tableau_bord"),
    ("tableau", "tableau_bord"),
    ("tableaux", "tableau_bord"),
)


def _normalize_for_embedding(text_value: str) -> str:
    """Replie les accents latins (NFKD) en minuscules tout en préservant l'arabe."""
    decomposed = unicodedata.normalize("NFKD", text_value)
    folded = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return folded.lower()


def _extract_stem(token: str) -> str | None:
    """Extrait une racine morphologique légère pour améliorer le rappel FR/EN."""
    for prefix, canonical in _DOMAIN_ROOT_PREFIXES:
        if token.startswith(prefix):
            return canonical
    if len(token) >= 6 and token.isascii() and token.isalpha():
        return token[:5]
    return None


def _hash_feature(feature: str, dimension: int) -> tuple[int, float]:
    """Projection signée déterministe (blake2b 64 bits) vers un index + signe {-1, +1}."""
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    idx = int.from_bytes(digest[:4], "big") % dimension
    sign = 1.0 if (digest[4] & 1) == 0 else -1.0
    return idx, sign


class LocalHashEmbeddings(Embeddings):
    """Embedder local multi-granularité (1536 dims, L2-normalisé, FR/EN/AR).

    Combine projection signée de unigrammes filtrés (hors mots vides), racines morphologiques,
    bigrammes d'expressions métier (ex. `power bi`, `secteur bancaire`, `data analyst`) et
    n-grammes de caractères avec pondération TF sous-linéaire (`1 + log(tf)`).
    Permet d'exécuter un RAG hybride (`pgvector` + FTS français + RRF) précis, déterministe et
    à zéro coût token sur une passerelle LLM chat-only (ex. AIGrid).
    """

    recommended_min_similarity: float = 0.16

    def __init__(self, dimension: int = LOCAL_HASH_EMBEDDING_DIMENSION) -> None:
        self._dimension = dimension

    def _embed(self, text_value: str) -> list[float]:
        vector = [0.0] * self._dimension
        normalized = _normalize_for_embedding(text_value)
        raw_tokens = _TOKEN_RE.findall(normalized)
        content_tokens = [tok for tok in raw_tokens if len(tok) >= 2 and tok not in _STOP_WORDS]
        if not content_tokens:
            content_tokens = [tok for tok in raw_tokens if len(tok) >= 2]
        if not content_tokens:
            vector[0] = 1.0
            return vector

        feature_counts: Counter[str] = Counter()
        feature_weights: dict[str, float] = {}

        def _add_feature(key: str, weight: float) -> None:
            feature_counts[key] += 1
            if key not in feature_weights or weight > feature_weights[key]:
                feature_weights[key] = weight

        for token in content_tokens:
            _add_feature(f"w:{token}", 2.5)
            stem = _extract_stem(token)
            if stem is not None:
                _add_feature(f"s:{stem}", 1.4)
            if len(token) >= 5:
                padded = f"<{token}>"
                # Limite à 12 char-4grams par mot long pour garder un vecteur équilibré
                max_pos = min(len(padded) - 3, 12)
                for pos in range(max_pos):
                    _add_feature(f"g:{padded[pos : pos + 4]}", 0.45)

        for left, right in itertools.pairwise(content_tokens):
            _add_feature(f"b:{left}_{right}", 2.0)

        for feat, count in feature_counts.items():
            tf_weight = (1.0 + math.log(count)) * feature_weights[feat]
            idx, sign = _hash_feature(feat, self._dimension)
            vector[idx] += sign * tf_weight

        norm = math.sqrt(sum(v * v for v in vector))
        if norm == 0.0:
            vector[0] = 1.0
            return vector
        return [round(v / norm, 6) for v in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(item) for item in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


_EXTERNAL_TRACING_ENV_VARS: tuple[str, ...] = (
    "LANGSMITH_TRACING",
    "LANGCHAIN_TRACING_V2",
    "LANGCHAIN_TRACING",
)


class LLMConfigurationError(RuntimeError):
    """Levée lorsque la configuration LLM requise (ex. LLM_API_KEY) est absente."""


def disable_external_tracing() -> None:
    """Force la désactivation de toute télémétrie externe LangSmith/LangChain."""
    for env_var in _EXTERNAL_TRACING_ENV_VARS:
        os.environ[env_var] = "false"
    os.environ.pop("LANGSMITH_API_KEY", None)
    os.environ.pop("LANGCHAIN_API_KEY", None)


def resolve_model_name(tier: LLMTier, settings: Settings | None = None) -> str:
    """Retourne le nom du modèle associé au palier (`fast` ou `smart`)."""
    active_settings = settings or get_settings()
    if tier == "fast":
        return active_settings.llm_fast_model
    return active_settings.llm_smart_model


def get_llm(
    tier: LLMTier = "fast",
    *,
    temperature: float | None = None,
    settings: Settings | None = None,
) -> BaseChatModel:
    """Instancie le client ChatModel centralisé pour le palier demandé (`fast` ou `smart`)."""
    disable_external_tracing()
    active_settings = settings or get_settings()

    if not active_settings.llm_api_key or not active_settings.llm_api_key.strip():
        raise LLMConfigurationError(
            "LLM_API_KEY est absente de l'environnement. "
            "Configurez LLM_API_KEY (et LLM_BASE_URL si fournisseur compatible OpenAI) dans .env."
        )

    model_name = resolve_model_name(tier, active_settings)
    chosen_temp = active_settings.llm_temperature if temperature is None else temperature

    return ChatOpenAI(
        model=model_name,
        api_key=SecretStr(active_settings.llm_api_key),
        base_url=active_settings.llm_base_url or None,
        temperature=chosen_temp,
        timeout=active_settings.llm_timeout_seconds,
        max_retries=active_settings.llm_max_retries,
    )


def get_embeddings(*, settings: Settings | None = None) -> Embeddings:
    """Instancie le client d'embeddings centralisé utilisé par l'indexation et le RAG pgvector."""
    disable_external_tracing()
    active_settings = settings or get_settings()

    if active_settings.llm_embedding_model.strip().lower() in _LOCAL_EMBEDDING_MODELS:
        return LocalHashEmbeddings()

    if not active_settings.llm_api_key or not active_settings.llm_api_key.strip():
        raise LLMConfigurationError(
            "LLM_API_KEY est absente de l'environnement pour générer les embeddings."
        )

    return OpenAIEmbeddings(
        model=active_settings.llm_embedding_model,
        openai_api_key=SecretStr(active_settings.llm_api_key),
        openai_api_base=active_settings.llm_base_url or None,
        request_timeout=active_settings.llm_timeout_seconds,
        max_retries=active_settings.llm_max_retries,
    )
