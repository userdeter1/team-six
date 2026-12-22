"""Découpage sémantique par section de CV multilingue (français, anglais, arabe).

Conformément à `architecture-agentique.md` (« Conception du RAG »), on découpe les CV par section
métier (`experiences`, `formations`, `competences`, `langues`, `projets`, `resume`, `autre`) plutôt
que par fenêtre fixe arbitraire, afin de préserver la frontière sémantique entre une expérience
professionnelle réelle et une formation courte.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

SectionName = Literal[
    "experiences",
    "formations",
    "competences",
    "langues",
    "projets",
    "resume",
    "autre",
]

DEFAULT_MAX_CHUNK_CHARS = 1800
DEFAULT_OVERLAP_CHARS = 150

# Caractères de contrôle / invisibles souvent présents dans les PDF natifs (notamment RTL arabe).
_CONTROL_CHARS_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u00ad\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]"
)
_HYPHEN_LINEBREAK_RE = re.compile(r"(?<=[A-Za-zÀ-ÿ])-\n(?=[a-zà-ÿ])")
_HORIZONTAL_SPACE_RE = re.compile(r"[ \t\u00a0\u2000-\u200a]+")
_EXCESS_BLANK_LINES_RE = re.compile(r"\n{3,}")
_DECORATIVE_EDGE_RE = re.compile(
    r"^[\s•●▪▫■□◆◇★☆\-\u2013\u2014=_|*#>«»\"'()\[\]]+"
    r"|[\s\-\u2013\u2014=_|*#«»\"'()\[\]]+$"
)
_INLINE_SEPARATOR_RE = re.compile(r"^(.{2,60}?)\s*[:\uff1a]\s*(.+)$")

# Aliases normalisés (sans accents latins, minuscules, espaces simples) par section canonique.
_SECTION_ALIASES: dict[SectionName, frozenset[str]] = {
    "experiences": frozenset(
        {
            "experience",
            "experiences",
            "experience professionnelle",
            "experiences professionnelles",
            "parcours professionnel",
            "parcours",
            "emplois",
            "emplois occupes",
            "postes occupes",
            "historique professionnel",
            "work experience",
            "professional experience",
            "employment history",
            "career history",
            "work history",
            "experience pro",
            "الخبرة المهنية",
            "الخبرات المهنية",
            "الخبرات",
            "الخبرة العملية",
            "المسار المهني",
        }
    ),
    "formations": frozenset(
        {
            "formation",
            "formations",
            "formation academique",
            "formations academiques",
            "formation initiale",
            "formations et diplomes",
            "diplomes et formations",
            "formations et certifications",
            "certifications et formations",
            "formations & certifications",
            "certifications & formations",
            "diplomes",
            "diplome",
            "etudes",
            "etudes et formations",
            "education",
            "education et formations",
            "certifications",
            "certificats",
            "cours et formations",
            "academic background",
            "training",
            "training and certifications",
            "certifications and training",
            "courses",
            "التكوين",
            "التكوين الاكاديمي",
            "التعليم",
            "الشهادات",
            "الشهادات والتكوين",
            "الدراسة",
            "المؤهلات العلمية",
        }
    ),
    "competences": frozenset(
        {
            "competence",
            "competences",
            "competences techniques",
            "competences cles",
            "competences metier",
            "competences informatiques",
            "savoir-faire",
            "savoir faire",
            "outils",
            "outils et technologies",
            "outils & technologies",
            "technologies",
            "stack technique",
            "environnement technique",
            "skills",
            "technical skills",
            "key skills",
            "core competencies",
            "tools and technologies",
            "tools & technologies",
            "competencies",
            "المهارات",
            "المهارات التقنية",
            "الكفاءات",
            "المهارات المهنية",
        }
    ),
    "langues": frozenset(
        {
            "langue",
            "langues",
            "langues parlees",
            "langues etrangeres",
            "languages",
            "spoken languages",
            "language skills",
            "اللغات",
        }
    ),
    "projets": frozenset(
        {
            "projet",
            "projets",
            "projets professionnels",
            "projets academiques",
            "projets personnels",
            "projets realises",
            "projets significatifs",
            "realisations",
            "realisations cles",
            "projects",
            "key projects",
            "personal projects",
            "academic projects",
            "selected projects",
            "المشاريع",
            "المشاريع المنجزة",
        }
    ),
    "resume": frozenset(
        {
            "profil",
            "profil professionnel",
            "resume",
            "resume professionnel",
            "a propos",
            "presentation",
            "objectif",
            "objectif professionnel",
            "synthese",
            "profile",
            "professional profile",
            "summary",
            "professional summary",
            "about",
            "about me",
            "objective",
            "نبذة",
            "نبذة عني",
            "ملخص",
            "ملخص مهني",
        }
    ),
}

_ALIAS_TO_SECTION: dict[str, SectionName] = {
    alias: section for section, aliases in _SECTION_ALIASES.items() for alias in aliases
}


@dataclass(frozen=True, slots=True)
class PageText:
    """Texte normalisé d'une page PDF (numérotation 1-based)."""

    page_number: int
    text: str


@dataclass(frozen=True, slots=True)
class DocumentChunkDraft:
    """Chunk sémantique prêt pour l'extraction structurée et la vectorisation."""

    section: SectionName
    chunk_index: int
    contenu: str
    page_start: int
    page_end: int

    @property
    def char_count(self) -> int:
        return len(self.contenu)


@dataclass(slots=True)
class _LineWithPage:
    text: str
    page_number: int


def normalize_cv_text(raw_text: str) -> str:
    """Nettoie et normalise le texte extrait d'un CV (français, anglais, arabe).

    - Normalise les formes de présentation Unicode (ligatures latines, formes arabes) via NFKC.
    - Supprime les octets NUL (rejetés par PostgreSQL) et les marqueurs invisibles/bidi.
    - Recolle les mots coupés en fin de ligne par un tiret sans altérer les plages de dates.
    """
    if not raw_text:
        return ""

    text = unicodedata.normalize("NFKC", raw_text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL_CHARS_RE.sub("", text)
    text = _HYPHEN_LINEBREAK_RE.sub("", text)

    cleaned_lines = [_HORIZONTAL_SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    joined = "\n".join(cleaned_lines)
    joined = _EXCESS_BLANK_LINES_RE.sub("\n\n", joined)
    return joined.strip()


def _normalize_heading_key(candidate: str) -> str:
    """Normalise un intitulé potentiel de section (sans accents latins, minuscules)."""
    stripped = _DECORATIVE_EDGE_RE.sub("", candidate.strip())
    # Supprime les diacritiques latins (é -> e) tout en conservant l'alphabet arabe intact.
    decomposed = unicodedata.normalize("NFD", stripped)
    without_combining = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    # Unifie les formes d'alif arabe (alif avec hamza/madda -> alif nu) pour un matching robuste.
    arabic_unified = (
        without_combining.replace("\u0623", "\u0627")
        .replace("\u0625", "\u0627")
        .replace("\u0622", "\u0627")
        .replace("\u0649", "\u064a")
    )
    compact = _HORIZONTAL_SPACE_RE.sub(" ", arabic_unified).strip().lower()
    return compact.rstrip(":\uff1a.")


def detect_section_heading(line: str) -> tuple[SectionName, str] | None:
    """Détecte si une ligne correspond à un en-tête de section de CV.

    Retourne `(section, inline_content)` si la ligne est un en-tête reconnu, sinon `None`.
    Une phrase descriptive contenant un mot-clé (ex. « Formation Power BI de 2 jours ») n'est
    pas reconnue comme en-tête car seul un intitulé canonique complet (ou suivi de `:`) matche.
    """
    stripped = line.strip()
    if not stripped or len(stripped) > 160:
        return None

    # 1. En-tête autonome (ex. "EXPÉRIENCES PROFESSIONNELLES", "=== Formations ===", "الخبرات")
    if len(stripped) <= 80:
        key = _normalize_heading_key(stripped)
        if key in _ALIAS_TO_SECTION:
            return (_ALIAS_TO_SECTION[key], "")

    # 2. En-tête en ligne avec deux-points (ex. "Langues : Français, Anglais, Arabe")
    inline_match = _INLINE_SEPARATOR_RE.match(stripped)
    if inline_match is not None:
        prefix, remainder = inline_match.group(1), inline_match.group(2).strip()
        key = _normalize_heading_key(prefix)
        if key in _ALIAS_TO_SECTION:
            return (_ALIAS_TO_SECTION[key], remainder)

    return None


def _split_long_lines(
    lines: list[_LineWithPage],
    *,
    max_chunk_chars: int,
    overlap_chars: int,
) -> list[tuple[str, int, int]]:
    """Découpe une section trop longue sur des frontières naturelles (paragraphes, puis lignes)."""
    full_text = "\n".join(item.text for item in lines).strip()
    if not full_text:
        return []

    first_page = lines[0].page_number
    last_page = lines[-1].page_number
    if len(full_text) <= max_chunk_chars:
        return [(full_text, first_page, last_page)]

    # Regroupe en paragraphes (séparés par une ligne vide) en conservant les numéros de page.
    blocks: list[list[_LineWithPage]] = []
    current_block: list[_LineWithPage] = []
    for item in lines:
        if not item.text:
            if current_block:
                blocks.append(current_block)
                current_block = []
        else:
            current_block.append(item)
    if current_block:
        blocks.append(current_block)

    # Si un bloc unique dépasse max_chunk_chars, on le fragmente ligne par ligne (ou par mots).
    atomic_units: list[_LineWithPage] = []
    for block in blocks:
        block_text = "\n".join(entry.text for entry in block)
        if len(block_text) <= max_chunk_chars:
            atomic_units.append(_LineWithPage(text=block_text, page_number=block[0].page_number))
            if block[-1].page_number != block[0].page_number:
                # Garde l'information de page de fin via des unités séparées si multi-pages.
                atomic_units.pop()
                atomic_units.extend(block)
        else:
            for entry in block:
                if len(entry.text) <= max_chunk_chars:
                    atomic_units.append(entry)
                else:
                    atomic_units.extend(
                        _split_oversized_line(
                            entry,
                            max_chunk_chars=max_chunk_chars,
                            overlap_chars=overlap_chars,
                        )
                    )

    chunks: list[tuple[str, int, int]] = []
    window: list[_LineWithPage] = []
    window_len = 0

    for unit in atomic_units:
        separator_len = 2 if window else 0
        if window and window_len + separator_len + len(unit.text) > max_chunk_chars:
            chunk_text = "\n\n".join(part.text for part in window).strip()
            if chunk_text:
                chunks.append((chunk_text, window[0].page_number, window[-1].page_number))

            # Conserve un recouvrement contextuel court depuis la fin de la fenêtre précédente.
            overlap_window: list[_LineWithPage] = []
            overlap_len = 0
            if overlap_chars > 0:
                for prev in reversed(window):
                    added = len(prev.text) + (2 if overlap_window else 0)
                    if overlap_window and overlap_len + added > overlap_chars:
                        break
                    if not overlap_window and len(prev.text) > overlap_chars:
                        tail = prev.text[-overlap_chars:].lstrip()
                        if tail:
                            overlap_window.append(
                                _LineWithPage(text=tail, page_number=prev.page_number)
                            )
                            overlap_len = len(tail)
                        break
                    overlap_window.insert(0, prev)
                    overlap_len += added

            window = overlap_window
            window_len = sum(len(p.text) for p in window) + max(0, len(window) - 1) * 2

        window.append(unit)
        window_len += (2 if len(window) > 1 else 0) + len(unit.text)

    if window:
        chunk_text = "\n\n".join(part.text for part in window).strip()
        if chunk_text:
            chunks.append((chunk_text, window[0].page_number, window[-1].page_number))

    return chunks


def _split_oversized_line(
    entry: _LineWithPage,
    *,
    max_chunk_chars: int,
    overlap_chars: int,
) -> list[_LineWithPage]:
    """Découpe une ligne unique excédant `max_chunk_chars` aux frontières de mots."""
    text = entry.text
    parts: list[_LineWithPage] = []
    step_overlap = min(overlap_chars, max_chunk_chars // 4)
    start = 0
    total = len(text)

    while start < total:
        end = min(start + max_chunk_chars, total)
        if end < total:
            space_pos = text.rfind(" ", start, end)
            if space_pos > start + max_chunk_chars // 2:
                end = space_pos
        segment = text[start:end].strip()
        if segment:
            parts.append(_LineWithPage(text=segment, page_number=entry.page_number))
        if end >= total:
            break
        next_start = max(end - step_overlap, start + 1)
        start = next_start

    return parts


def chunk_cv_pages(
    pages: Sequence[PageText],
    *,
    max_chunk_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> list[DocumentChunkDraft]:
    """Découpe les pages normalisées d'un CV en chunks sémantiques par section.

    Conserve `page_start` et `page_end` pour les citations cliquables côté RAG.
    """
    if max_chunk_chars <= 0:
        raise ValueError("max_chunk_chars doit être strictement positif.")
    if overlap_chars < 0 or overlap_chars >= max_chunk_chars:
        raise ValueError("overlap_chars doit être compris entre 0 et max_chunk_chars - 1.")

    sections_acc: list[tuple[SectionName, list[_LineWithPage]]] = []
    current_section: SectionName = "autre"
    current_lines: list[_LineWithPage] = []

    def _flush_current() -> None:
        nonlocal current_lines
        trimmed = list(current_lines)
        while trimmed and not trimmed[0].text:
            trimmed.pop(0)
        while trimmed and not trimmed[-1].text:
            trimmed.pop()
        if trimmed:
            sections_acc.append((current_section, trimmed))
        current_lines = []

    for page in pages:
        normalized = normalize_cv_text(page.text)
        if not normalized:
            continue
        for raw_line in normalized.split("\n"):
            heading = detect_section_heading(raw_line)
            if heading is not None:
                section_name, inline_content = heading
                _flush_current()
                current_section = section_name
                if inline_content:
                    current_lines.append(
                        _LineWithPage(text=inline_content, page_number=page.page_number)
                    )
            else:
                current_lines.append(_LineWithPage(text=raw_line, page_number=page.page_number))

    _flush_current()

    drafts: list[DocumentChunkDraft] = []
    chunk_idx = 0
    for section_name, section_lines in sections_acc:
        split_items = _split_long_lines(
            section_lines,
            max_chunk_chars=max_chunk_chars,
            overlap_chars=overlap_chars,
        )
        for content, page_start, page_end in split_items:
            drafts.append(
                DocumentChunkDraft(
                    section=section_name,
                    chunk_index=chunk_idx,
                    contenu=content,
                    page_start=page_start,
                    page_end=page_end,
                )
            )
            chunk_idx += 1

    return drafts


def chunk_cv_text(
    text: str,
    *,
    max_chunk_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> list[DocumentChunkDraft]:
    """Raccourci pour découper un texte brut mono-page en chunks sémantiques par section."""
    return chunk_cv_pages(
        [PageText(page_number=1, text=text)],
        max_chunk_chars=max_chunk_chars,
        overlap_chars=overlap_chars,
    )
