"""Règles métier du module candidatures (Étapes 5 & 6, RG-14 à RG-17)."""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from sqlalchemy import ColumnElement, asc, desc, func, nulls_last, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from recrutement_api.modules.candidatures.models import (
    AvisManager,
    CanalSource,
    Candidat,
    Candidature,
    CandidatureTransition,
    CategorieCritere,
    Motif,
    MotifApplicableA,
    StatutCandidature,
    ValeurAvisManager,
)
from recrutement_api.modules.candidatures.ports import (
    ActorContext,
    AuditPort,
    CriteriumDefinition,
)
from recrutement_api.modules.candidatures.schemas import (
    AvisManagerRead,
    CandidatSummaryRead,
    CandidatureDetailRead,
    CandidatureListItemRead,
    CandidaturePageRead,
    CandidatureSortField,
    CandidatureTransitionRead,
    MeCandidaturePageRead,
    MeCandidatureRead,
    SortDirection,
)

MAX_PAGE_SIZE = 100
_SCORE_QUANT = Decimal("0.01")
_ZERO = Decimal("0")
_HUNDRED = Decimal("100")

# Machine à états stricte : un même candidat possède un statut indépendant par offre.
ALLOWED_TRANSITIONS: dict[StatutCandidature, frozenset[StatutCandidature]] = {
    StatutCandidature.RECUE: frozenset({StatutCandidature.EN_ANALYSE, StatutCandidature.ECARTEE}),
    StatutCandidature.EN_ANALYSE: frozenset(
        {StatutCandidature.PRESELECTIONNEE, StatutCandidature.ECARTEE}
    ),
    StatutCandidature.PRESELECTIONNEE: frozenset(
        {StatutCandidature.ENTRETIEN_PLANIFIE, StatutCandidature.ECARTEE}
    ),
    StatutCandidature.ENTRETIEN_PLANIFIE: frozenset(
        {
            StatutCandidature.REPORT_A_TRAITER,
            StatutCandidature.REPROGRAMME,
            StatutCandidature.EVALUEE,
            StatutCandidature.ECARTEE,
        }
    ),
    StatutCandidature.REPORT_A_TRAITER: frozenset(
        {
            StatutCandidature.REPROGRAMME,
            StatutCandidature.ENTRETIEN_PLANIFIE,
            StatutCandidature.ECARTEE,
        }
    ),
    StatutCandidature.REPROGRAMME: frozenset(
        {
            StatutCandidature.ENTRETIEN_PLANIFIE,
            StatutCandidature.REPORT_A_TRAITER,
            StatutCandidature.EVALUEE,
            StatutCandidature.ECARTEE,
        }
    ),
    StatutCandidature.EVALUEE: frozenset(
        {StatutCandidature.EN_DECISION, StatutCandidature.ECARTEE}
    ),
    StatutCandidature.EN_DECISION: frozenset(
        {StatutCandidature.RETENUE, StatutCandidature.NON_RETENUE}
    ),
    StatutCandidature.ECARTEE: frozenset(),
    StatutCandidature.RETENUE: frozenset(),
    StatutCandidature.NON_RETENUE: frozenset(),
}


class CandidatureDomainError(Exception):
    """Classe mère des erreurs métier du module candidatures."""


class CandidatureNotFoundError(CandidatureDomainError):
    """Candidature introuvable."""


class AvisManagerNotFoundError(CandidatureDomainError):
    """Demande d'avis manager introuvable pour cette candidature."""


class ForbiddenAccessError(CandidatureDomainError):
    """Accès interdit au regard du rôle ou du périmètre utilisateur."""


class InvalidTransitionError(CandidatureDomainError):
    """Transition de statut non autorisée par la machine à états."""


class MotifRequiredError(CandidatureDomainError):
    """Motif manquant ou invalide lors d'un écartement / refus."""


class DuplicateCandidatureError(CandidatureDomainError):
    """Un candidat ne peut pas postuler deux fois à la même offre."""


class InvalidScoringInputError(CandidatureDomainError):
    """Entrée invalide pour le calcul déterministe du score."""


@dataclass(frozen=True, slots=True)
class CriterionScoreBreakdown:
    critere_id: str | int
    libelle: str
    categorie: CategorieCritere
    poids: Decimal
    score_brut: Decimal
    contribution: Decimal


@dataclass(frozen=True, slots=True)
class DeterministicScoreResult:
    score_indispensables: Decimal | None
    score_formables: Decimal | None
    score_total: Decimal
    details: tuple[CriterionScoreBreakdown, ...]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _quantize_score(value: Decimal) -> Decimal:
    return value.quantize(_SCORE_QUANT, rounding=ROUND_HALF_UP)


def _escape_like_pattern(raw: str) -> str:
    """Échappe les jokers LIKE/ILIKE pour éviter toute recherche abusive."""
    return raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _normalize_criterion_score(raw_value: Decimal | float | int | bool | None) -> Decimal:
    if raw_value is None:
        return _ZERO
    if isinstance(raw_value, bool):
        return _HUNDRED if raw_value else _ZERO
    try:
        score = Decimal(str(raw_value))
    except InvalidOperation as exc:
        msg = f"Note de critère invalide : {raw_value!r}"
        raise InvalidScoringInputError(msg) from exc
    if not score.is_finite() or score < _ZERO or score > _HUNDRED:
        msg = f"La note d'un critère doit être comprise entre 0 et 100 (reçu : {score})."
        raise InvalidScoringInputError(msg)
    return score


def _weighted_average(pairs: Sequence[tuple[Decimal, Decimal]]) -> Decimal | None:
    total_weight = sum((weight for _, weight in pairs), start=_ZERO)
    if total_weight <= _ZERO:
        return None
    weighted_sum = sum((score * weight for score, weight in pairs), start=_ZERO)
    return _quantize_score(weighted_sum / total_weight)


def compute_deterministic_score(
    criteria: Sequence[CriteriumDefinition],
    evaluations: Mapping[str | int, Decimal | float | int | bool | None],
) -> DeterministicScoreResult:
    """Calcule de manière purement déterministe les scores d'une candidature (RG-17).

    Les critères sont lus exclusivement depuis `criteria` (issus de la `fiche_version`
    active). Toute autre clé éventuelle présente dans `evaluations` (ex. nom, âge,
    sexe, photo, adresse) est strictement ignorée afin de garantir l'absence totale
    de biais personnel.
    """
    if not criteria:
        return DeterministicScoreResult(
            score_indispensables=None,
            score_formables=None,
            score_total=_ZERO.quantize(_SCORE_QUANT),
            details=(),
        )

    total_pairs: list[tuple[Decimal, Decimal]] = []
    indispensables_pairs: list[tuple[Decimal, Decimal]] = []
    formables_pairs: list[tuple[Decimal, Decimal]] = []
    raw_entries: list[tuple[CriteriumDefinition, Decimal]] = []

    for critere in criteria:
        if critere.poids < _ZERO or not critere.poids.is_finite():
            msg = f"Le poids du critère {critere.id!r} doit être positif ou nul."
            raise InvalidScoringInputError(msg)
        if critere.poids == _ZERO:
            continue

        if critere.id in evaluations:
            raw_score = evaluations[critere.id]
        else:
            raw_score = evaluations.get(str(critere.id))
        score_brut = _normalize_criterion_score(raw_score)

        raw_entries.append((critere, score_brut))
        total_pairs.append((score_brut, critere.poids))
        if critere.categorie == CategorieCritere.INDISPENSABLE:
            indispensables_pairs.append((score_brut, critere.poids))
        else:
            formables_pairs.append((score_brut, critere.poids))

    total_weight = sum((weight for _, weight in total_pairs), start=_ZERO)
    if total_weight <= _ZERO:
        return DeterministicScoreResult(
            score_indispensables=None,
            score_formables=None,
            score_total=_ZERO.quantize(_SCORE_QUANT),
            details=(),
        )

    details = tuple(
        CriterionScoreBreakdown(
            critere_id=critere.id,
            libelle=critere.libelle,
            categorie=critere.categorie,
            poids=critere.poids,
            score_brut=_quantize_score(score_brut),
            contribution=_quantize_score((score_brut * critere.poids) / total_weight),
        )
        for critere, score_brut in raw_entries
    )

    score_total = _weighted_average(total_pairs)
    if score_total is None:
        score_total = _ZERO.quantize(_SCORE_QUANT)
    return DeterministicScoreResult(
        score_indispensables=_weighted_average(indispensables_pairs),
        score_formables=_weighted_average(formables_pairs),
        score_total=score_total,
        details=details,
    )


def apply_deterministic_score(
    session: Session,
    candidature: Candidature,
    criteria: Sequence[CriteriumDefinition],
    evaluations: Mapping[str | int, Decimal | float | int | bool | None],
) -> DeterministicScoreResult:
    """Calcule et persiste les trois sous-scores déterministes sur la candidature."""
    result = compute_deterministic_score(criteria, evaluations)
    candidature.score_indispensables = result.score_indispensables
    candidature.score_formables = result.score_formables
    candidature.score_total = result.score_total
    session.add(candidature)
    session.commit()
    session.refresh(candidature)
    return result


def get_or_create_candidat(
    session: Session,
    *,
    email: str,
    nom: str,
    prenom: str,
    telephone: str | None = None,
    user_id: int | None = None,
) -> Candidat:
    normalized_email = email.strip().lower()
    existing = session.exec(select(Candidat).where(Candidat.email == normalized_email)).first()
    if existing is not None:
        return existing

    candidat = Candidat(
        user_id=user_id,
        email=normalized_email,
        nom=nom.strip(),
        prenom=prenom.strip(),
        telephone=telephone.strip() if telephone else None,
    )
    session.add(candidat)
    session.commit()
    session.refresh(candidat)
    return candidat


def create_candidature(
    session: Session,
    *,
    candidat_id: int,
    offre_id: int,
    canal_source: CanalSource,
    pieces_manquantes: Sequence[str] = (),
    recue_le: datetime | None = None,
) -> Candidature:
    """Crée une candidature rattachée à une offre (multi-candidatures supportées)."""
    candidature = Candidature(
        candidat_id=candidat_id,
        offre_id=offre_id,
        canal_source=canal_source.value,
        statut=StatutCandidature.RECUE.value,
        pieces_manquantes=list(pieces_manquantes),
        recue_le=recue_le or _utc_now(),
    )
    session.add(candidature)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        msg = f"Le candidat {candidat_id} a déjà postulé à l'offre {offre_id}."
        raise DuplicateCandidatureError(msg) from exc
    session.refresh(candidature)
    return candidature


def list_motifs(
    session: Session,
    *,
    applicable_a: MotifApplicableA | None = None,
) -> list[Motif]:
    stmt = select(Motif)
    if applicable_a is not None:
        stmt = stmt.where(Motif.applicable_a == applicable_a.value)
    stmt = stmt.order_by(asc(Motif.code))
    return list(session.exec(stmt).all())


def _col(attr: Any) -> Any:
    """Annotation utilitaire pour typer proprement les expressions de colonnes SQLModel."""
    return attr


def list_offre_candidatures(
    session: Session,
    *,
    offre_id: int,
    q: str | None = None,
    statut: StatutCandidature | None = None,
    canal_source: CanalSource | None = None,
    sort_by: CandidatureSortField = CandidatureSortField.RECUE_LE,
    sort_dir: SortDirection = SortDirection.DESC,
    page: int = 1,
    page_size: int = 20,
) -> CandidaturePageRead:
    """Liste paginée sans N+1 (JOIN unique candidat + agrégat GROUP BY statut)."""
    bounded_page = max(1, page)
    bounded_size = max(1, min(page_size, MAX_PAGE_SIZE))

    filters: list[ColumnElement[bool]] = [_col(Candidature.offre_id) == offre_id]
    if statut is not None:
        filters.append(_col(Candidature.statut) == statut.value)
    if canal_source is not None:
        filters.append(_col(Candidature.canal_source) == canal_source.value)
    if q is not None and q.strip():
        pattern = f"%{_escape_like_pattern(q.strip())}%"
        filters.append(
            or_(
                _col(Candidat.nom).ilike(pattern, escape="\\"),
                _col(Candidat.prenom).ilike(pattern, escape="\\"),
                _col(Candidat.email).ilike(pattern, escape="\\"),
            )
        )

    count_stmt = (
        select(func.count(_col(Candidature.id)))
        .select_from(Candidature)
        .join(Candidat, _col(Candidature.candidat_id) == _col(Candidat.id))
        .where(*filters)
    )
    total = int(session.exec(count_stmt).one())

    sort_column_map: dict[CandidatureSortField, Any] = {
        CandidatureSortField.SCORE_TOTAL: Candidature.score_total,
        CandidatureSortField.SCORE_INDISPENSABLES: Candidature.score_indispensables,
        CandidatureSortField.RECUE_LE: Candidature.recue_le,
    }
    sort_col = _col(sort_column_map[sort_by])
    primary_order = desc(sort_col) if sort_dir == SortDirection.DESC else asc(sort_col)
    if sort_by in (
        CandidatureSortField.SCORE_TOTAL,
        CandidatureSortField.SCORE_INDISPENSABLES,
    ):
        primary_order = nulls_last(primary_order)

    data_stmt = (
        select(Candidature, Candidat)
        .join(Candidat, _col(Candidature.candidat_id) == _col(Candidat.id))
        .where(*filters)
        .order_by(primary_order, asc(_col(Candidature.id)))
        .offset((bounded_page - 1) * bounded_size)
        .limit(bounded_size)
    )
    rows = session.exec(data_stmt).all()

    counts_stmt = (
        select(_col(Candidature.statut), func.count(_col(Candidature.id)))
        .where(_col(Candidature.offre_id) == offre_id)
        .group_by(_col(Candidature.statut))
    )
    counts_by_statut = {str(s): int(c) for s, c in session.exec(counts_stmt).all()}

    items = [
        CandidatureListItemRead(
            id=_require_id(cand.id),
            offre_id=cand.offre_id,
            candidat=CandidatSummaryRead(
                id=_require_id(person.id),
                email=person.email,
                nom=person.nom,
                prenom=person.prenom,
                telephone=person.telephone,
            ),
            canal_source=CanalSource(cand.canal_source),
            statut=StatutCandidature(cand.statut),
            pieces_manquantes=list(cand.pieces_manquantes),
            score_indispensables=cand.score_indispensables,
            score_formables=cand.score_formables,
            score_total=cand.score_total,
            recue_le=cand.recue_le,
        )
        for cand, person in rows
    ]
    total_pages = math.ceil(total / bounded_size) if total > 0 else 0

    return CandidaturePageRead(
        items=items,
        total=total,
        page=bounded_page,
        page_size=bounded_size,
        total_pages=total_pages,
        counts_by_statut=counts_by_statut,
    )


def _require_id(entity_id: int | None) -> int:
    if entity_id is None:
        msg = "Identifiant de l'entité absent après persistance."
        raise RuntimeError(msg)
    return entity_id


def _load_candidature_with_candidat(
    session: Session,
    candidature_id: int,
) -> tuple[Candidature, Candidat]:
    row = session.exec(
        select(Candidature, Candidat)
        .join(Candidat, _col(Candidature.candidat_id) == _col(Candidat.id))
        .where(_col(Candidature.id) == candidature_id)
    ).first()
    if row is None:
        msg = f"Candidature {candidature_id} introuvable."
        raise CandidatureNotFoundError(msg)
    return row[0], row[1]


def get_candidature_detail(
    session: Session,
    *,
    candidature_id: int,
    actor: ActorContext,
) -> CandidatureDetailRead:
    """Retourne le dossier complet (3 requêtes bornées, sans N+1)."""
    candidature, candidat = _load_candidature_with_candidat(session, candidature_id)

    if actor.role == "candidat":
        owns_by_user = candidat.user_id is not None and candidat.user_id == actor.user_id
        owns_by_candidat_id = actor.candidat_id is not None and candidat.id == actor.candidat_id
        if not (owns_by_user or owns_by_candidat_id):
            msg = "Accès interdit à cette candidature."
            raise ForbiddenAccessError(msg)

    transitions = list(
        session.exec(
            select(CandidatureTransition)
            .where(_col(CandidatureTransition.candidature_id) == candidature_id)
            .order_by(
                asc(_col(CandidatureTransition.created_at)),
                asc(_col(CandidatureTransition.id)),
            )
        ).all()
    )
    avis_list = list(
        session.exec(
            select(AvisManager)
            .where(_col(AvisManager.candidature_id) == candidature_id)
            .order_by(asc(_col(AvisManager.created_at)), asc(_col(AvisManager.id)))
        ).all()
    )

    return CandidatureDetailRead(
        id=_require_id(candidature.id),
        offre_id=candidature.offre_id,
        candidat=CandidatSummaryRead(
            id=_require_id(candidat.id),
            email=candidat.email,
            nom=candidat.nom,
            prenom=candidat.prenom,
            telephone=candidat.telephone,
        ),
        canal_source=CanalSource(candidature.canal_source),
        statut=StatutCandidature(candidature.statut),
        pieces_manquantes=list(candidature.pieces_manquantes),
        score_indispensables=candidature.score_indispensables,
        score_formables=candidature.score_formables,
        score_total=candidature.score_total,
        recue_le=candidature.recue_le,
        transitions=[CandidatureTransitionRead.model_validate(t) for t in transitions],
        avis_manager=[AvisManagerRead.model_validate(a) for a in avis_list],
    )


def _resolve_and_validate_motif(
    session: Session,
    *,
    vers: StatutCandidature,
    motif_id: int | None,
    motif_explicite: str | None,
) -> tuple[Motif | None, str | None]:
    motif_row: Motif | None = None
    if motif_id is not None:
        motif_row = session.get(Motif, motif_id)
        if motif_row is None:
            msg = f"Motif {motif_id} introuvable."
            raise MotifRequiredError(msg)

    clean_explicite = motif_explicite.strip() if motif_explicite else None
    clean_explicite = clean_explicite or None

    if vers == StatutCandidature.ECARTEE:
        if motif_row is not None and motif_row.applicable_a != MotifApplicableA.ECART.value:
            msg = "Le motif sélectionné n'est pas applicable à un écartement."
            raise MotifRequiredError(msg)
        if motif_row is None and clean_explicite is None:
            msg = "Un motif (`motif_id` ou `motif_explicite`) est obligatoire pour écarter."
            raise MotifRequiredError(msg)

    if (
        vers == StatutCandidature.NON_RETENUE
        and motif_row is not None
        and motif_row.applicable_a != MotifApplicableA.NON_RETENU.value
    ):
        msg = "Le motif sélectionné n'est pas applicable à une non-sélection finale."
        raise MotifRequiredError(msg)

    motif_label = motif_row.libelle if motif_row is not None else clean_explicite
    return motif_row, motif_label


def transition_candidature(
    session: Session,
    *,
    candidature_id: int,
    vers: StatutCandidature,
    actor: ActorContext,
    audit_port: AuditPort,
    motif_id: int | None = None,
    motif_explicite: str | None = None,
    commentaire: str | None = None,
    via_ia: bool = False,
) -> CandidatureTransition:
    """Applique une transition d'état validée, historisée et auditée (RG-15)."""
    candidature = session.get(Candidature, candidature_id)
    if candidature is None:
        msg = f"Candidature {candidature_id} introuvable."
        raise CandidatureNotFoundError(msg)

    current_status = StatutCandidature(candidature.statut)
    if vers not in ALLOWED_TRANSITIONS[current_status]:
        msg = f"Transition non autorisée de {current_status.value} vers {vers.value}."
        raise InvalidTransitionError(msg)

    motif_row, motif_label = _resolve_and_validate_motif(
        session,
        vers=vers,
        motif_id=motif_id,
        motif_explicite=motif_explicite,
    )

    stored_commentaire = commentaire.strip() if commentaire else None
    stored_commentaire = stored_commentaire or None
    if stored_commentaire is None and motif_row is None and motif_label is not None:
        stored_commentaire = motif_label

    candidature.statut = vers.value
    transition = CandidatureTransition(
        candidature_id=candidature_id,
        de=current_status.value,
        vers=vers.value,
        motif_id=motif_row.id if motif_row is not None else None,
        commentaire=stored_commentaire,
        actor_id=actor.user_id,
        via_ia=via_ia,
    )
    session.add(candidature)
    session.add(transition)
    session.flush()

    action = (
        "candidature.ecarter" if vers == StatutCandidature.ECARTEE else "candidature.transition"
    )
    audit_port.record_event(
        session,
        action=action,
        entity_type="candidature",
        entity_id=candidature_id,
        actor=actor,
        old_status=current_status.value,
        new_status=vers.value,
        motif=motif_label,
        offre_id=candidature.offre_id,
        via_ia=via_ia,
        metadata={
            "transition_id": _require_id(transition.id),
            "motif_id": motif_row.id if motif_row is not None else None,
            "motif_code": motif_row.code if motif_row is not None else None,
        },
    )

    session.commit()
    session.refresh(transition)
    return transition


def request_avis_manager(
    session: Session,
    *,
    candidature_id: int,
    question: str,
    actor: ActorContext,
    audit_port: AuditPort,
) -> AvisManager:
    """Crée une demande d'avis manager non bloquante."""
    candidature = session.get(Candidature, candidature_id)
    if candidature is None:
        msg = f"Candidature {candidature_id} introuvable."
        raise CandidatureNotFoundError(msg)

    avis = AvisManager(
        candidature_id=candidature_id,
        demande_par=actor.user_id,
        question=question.strip(),
    )
    session.add(avis)
    session.flush()

    audit_port.record_event(
        session,
        action="candidature.avis_manager_demande",
        entity_type="avis_manager",
        entity_id=_require_id(avis.id),
        actor=actor,
        offre_id=candidature.offre_id,
        metadata={"candidature_id": candidature_id},
    )

    session.commit()
    session.refresh(avis)
    return avis


def respond_avis_manager(
    session: Session,
    *,
    candidature_id: int,
    avis_id: int,
    valeur_avis: ValeurAvisManager,
    commentaire: str | None,
    actor: ActorContext,
    audit_port: AuditPort,
) -> AvisManager:
    """Enregistre la réponse du manager à une demande d'avis existante."""
    avis = session.exec(
        select(AvisManager).where(
            _col(AvisManager.id) == avis_id,
            _col(AvisManager.candidature_id) == candidature_id,
        )
    ).first()
    if avis is None:
        msg = f"Avis manager {avis_id} introuvable pour la candidature {candidature_id}."
        raise AvisManagerNotFoundError(msg)

    candidature = session.get(Candidature, candidature_id)
    if candidature is None:
        msg = f"Candidature {candidature_id} introuvable."
        raise CandidatureNotFoundError(msg)

    avis.avis = valeur_avis.value
    avis.commentaire = commentaire.strip() if commentaire else None
    avis.repondu_le = _utc_now()
    session.add(avis)
    session.flush()

    audit_port.record_event(
        session,
        action="candidature.avis_manager_repondu",
        entity_type="avis_manager",
        entity_id=_require_id(avis.id),
        actor=actor,
        offre_id=candidature.offre_id,
        metadata={"candidature_id": candidature_id, "avis": valeur_avis.value},
    )

    session.commit()
    session.refresh(avis)
    return avis


def list_me_candidatures(
    session: Session,
    *,
    actor: ActorContext,
    page: int = 1,
    page_size: int = 20,
) -> MeCandidaturePageRead:
    """Retourne uniquement les candidatures du candidat connecté (statuts indépendants)."""
    bounded_page = max(1, page)
    bounded_size = max(1, min(page_size, MAX_PAGE_SIZE))

    candidat_stmt = select(Candidat)
    if actor.candidat_id is not None:
        candidat_stmt = candidat_stmt.where(
            or_(
                _col(Candidat.user_id) == actor.user_id,
                _col(Candidat.id) == actor.candidat_id,
            )
        )
    else:
        candidat_stmt = candidat_stmt.where(_col(Candidat.user_id) == actor.user_id)

    candidat = session.exec(candidat_stmt).first()
    if candidat is None:
        return MeCandidaturePageRead(
            items=[],
            total=0,
            page=bounded_page,
            page_size=bounded_size,
            total_pages=0,
        )

    total = int(
        session.exec(
            select(func.count(_col(Candidature.id))).where(
                _col(Candidature.candidat_id) == candidat.id
            )
        ).one()
    )

    last_transition_sq = (
        select(
            _col(CandidatureTransition.candidature_id).label("cid"),
            func.max(_col(CandidatureTransition.created_at)).label("last_updated"),
        )
        .group_by(_col(CandidatureTransition.candidature_id))
        .subquery()
    )

    rows = session.exec(
        select(Candidature, last_transition_sq.c.last_updated)
        .outerjoin(
            last_transition_sq,
            _col(Candidature.id) == last_transition_sq.c.cid,
        )
        .where(_col(Candidature.candidat_id) == candidat.id)
        .order_by(desc(_col(Candidature.recue_le)), desc(_col(Candidature.id)))
        .offset((bounded_page - 1) * bounded_size)
        .limit(bounded_size)
    ).all()

    items = [
        MeCandidatureRead(
            id=_require_id(cand.id),
            offre_id=cand.offre_id,
            canal_source=CanalSource(cand.canal_source),
            statut=StatutCandidature(cand.statut),
            pieces_manquantes=list(cand.pieces_manquantes),
            recue_le=cand.recue_le,
            derniere_mise_a_jour=last_updated if last_updated is not None else cand.recue_le,
        )
        for cand, last_updated in rows
    ]
    total_pages = math.ceil(total / bounded_size) if total > 0 else 0

    return MeCandidaturePageRead(
        items=items,
        total=total,
        page=bounded_page,
        page_size=bounded_size,
        total_pages=total_pages,
    )


@dataclass(frozen=True, slots=True)
class ChannelCandidatureStats:
    """Agrégats d'efficacité par `canal_source` (consommés par `offres` / A3)."""

    canal_source: CanalSource
    nb_candidatures: int
    nb_preselectionnees: int
    nb_retenues: int


_PRESELECTED_OR_FURTHER: frozenset[str] = frozenset(
    {
        StatutCandidature.PRESELECTIONNEE.value,
        StatutCandidature.ENTRETIEN_PLANIFIE.value,
        StatutCandidature.REPORT_A_TRAITER.value,
        StatutCandidature.REPROGRAMME.value,
        StatutCandidature.EVALUEE.value,
        StatutCandidature.EN_DECISION.value,
        StatutCandidature.RETENUE.value,
        StatutCandidature.NON_RETENUE.value,
    }
)


def get_channel_candidature_stats(
    session: Session,
    *,
    offre_ids: Sequence[int] | None = None,
) -> dict[CanalSource, ChannelCandidatureStats]:
    """Agrège candidatures reçues, présélectionnées et retenues par `canal_source`."""
    if offre_ids is not None and len(offre_ids) == 0:
        return {}

    stmt = select(_col(Candidature.canal_source), _col(Candidature.statut))
    if offre_ids is not None:
        stmt = stmt.where(_col(Candidature.offre_id).in_(offre_ids))

    rows = session.exec(stmt).all()
    totals: dict[CanalSource, list[int]] = {}
    for raw_canal, raw_statut in rows:
        canal = CanalSource(raw_canal)
        counters = totals.setdefault(canal, [0, 0, 0])
        counters[0] += 1
        if raw_statut in _PRESELECTED_OR_FURTHER:
            counters[1] += 1
        if raw_statut == StatutCandidature.RETENUE.value:
            counters[2] += 1

    return {
        canal: ChannelCandidatureStats(
            canal_source=canal,
            nb_candidatures=counts[0],
            nb_preselectionnees=counts[1],
            nb_retenues=counts[2],
        )
        for canal, counts in totals.items()
    }


@dataclass(frozen=True, slots=True)
class CandidatureAccessSnapshot:
    """Projection légère d'une candidature pour les contrôles ABAC (`documents` / RAG)."""

    id: int
    offre_id: int
    candidat_id: int
    candidat_user_id: int | None
    statut: StatutCandidature
    canal_source: CanalSource


def get_candidature_access_snapshot(
    session: Session,
    candidature_id: int,
) -> CandidatureAccessSnapshot | None:
    """Retourne les métadonnées ABAC d'une candidature sans exposer son modèle ORM."""
    row = session.exec(
        select(Candidature, Candidat)
        .join(Candidat, _col(Candidat.id) == _col(Candidature.candidat_id))
        .where(_col(Candidature.id) == candidature_id)
    ).first()
    if row is None:
        return None
    cand, candidat = row
    return CandidatureAccessSnapshot(
        id=_require_id(cand.id),
        offre_id=cand.offre_id,
        candidat_id=_require_id(candidat.id),
        candidat_user_id=candidat.user_id,
        statut=StatutCandidature(cand.statut),
        canal_source=CanalSource(cand.canal_source),
    )


def list_candidature_ids_by_scope(
    session: Session,
    *,
    offre_ids: Sequence[int] | None = None,
    statuts: Collection[StatutCandidature] | None = None,
    candidat_user_id: int | None = None,
    candidature_ids: Sequence[int] | None = None,
    candidature_id: int | None = None,
) -> list[int]:
    """Retourne les identifiants de candidatures correspondant aux filtres ABAC."""
    if offre_ids is not None and len(offre_ids) == 0:
        return []
    if statuts is not None and len(statuts) == 0:
        return []
    if candidature_ids is not None and len(candidature_ids) == 0:
        return []

    stmt = select(_col(Candidature.id))
    if candidat_user_id is not None:
        stmt = stmt.join(Candidat, _col(Candidat.id) == _col(Candidature.candidat_id)).where(
            _col(Candidat.user_id) == candidat_user_id
        )
    if offre_ids is not None:
        stmt = stmt.where(_col(Candidature.offre_id).in_(offre_ids))
    if statuts is not None:
        statut_values = [item.value for item in statuts]
        stmt = stmt.where(_col(Candidature.statut).in_(statut_values))
    if candidature_ids is not None:
        stmt = stmt.where(_col(Candidature.id).in_(candidature_ids))
    if candidature_id is not None:
        stmt = stmt.where(_col(Candidature.id) == candidature_id)

    rows = session.exec(stmt.order_by(asc(_col(Candidature.id)))).all()
    return [int(row) for row in rows if row is not None]


@dataclass(frozen=True, slots=True)
class CandidatureInterviewContext:
    """Contexte complet d'une candidature pour la planification d'entretien (BE-08)."""

    id: int
    offre_id: int
    candidat_id: int
    candidat_user_id: int | None
    candidat_email: str
    candidat_nom: str
    candidat_prenom: str
    statut: StatutCandidature


def get_candidature_interview_context(
    session: Session,
    candidature_id: int,
) -> CandidatureInterviewContext | None:
    """Retourne les informations candidat + offre d'une candidature sans exposer son ORM."""
    row = session.exec(
        select(Candidature, Candidat)
        .join(Candidat, _col(Candidat.id) == _col(Candidature.candidat_id))
        .where(_col(Candidature.id) == candidature_id)
    ).first()
    if row is None:
        return None
    cand, candidat = row
    return CandidatureInterviewContext(
        id=_require_id(cand.id),
        offre_id=cand.offre_id,
        candidat_id=_require_id(candidat.id),
        candidat_user_id=candidat.user_id,
        candidat_email=candidat.email,
        candidat_nom=candidat.nom,
        candidat_prenom=candidat.prenom,
        statut=StatutCandidature(cand.statut),
    )


def sync_candidature_status_from_entretien(
    session: Session,
    *,
    candidature_id: int,
    target_status: StatutCandidature,
    actor_id: int | None,
    commentaire: str | None = None,
    via_ia: bool = False,
) -> tuple[StatutCandidature, StatutCandidature] | None:
    """Synchronise le statut d'une candidature depuis `entretiens` dans la transaction courante.

    N'effectue aucun `commit()` (uniquement `flush()`) afin de garantir l'atomicité métier.
    """
    candidature = session.get(Candidature, candidature_id)
    if candidature is None:
        return None

    current_status = StatutCandidature(candidature.statut)
    if current_status == target_status:
        return None
    if target_status not in ALLOWED_TRANSITIONS[current_status]:
        return None

    candidature.statut = target_status.value
    transition = CandidatureTransition(
        candidature_id=candidature_id,
        de=current_status.value,
        vers=target_status.value,
        motif_id=None,
        commentaire=commentaire.strip() if commentaire and commentaire.strip() else None,
        actor_id=actor_id,
        via_ia=via_ia,
    )
    session.add(candidature)
    session.add(transition)
    session.flush()
    return current_status, target_status


def get_candidat_id_by_user_id(session: Session, user_id: int) -> int | None:
    """Retourne le `candidats.id` associé à un `users.id` (utilisé par `notifications`)."""
    row = session.exec(select(_col(Candidat.id)).where(_col(Candidat.user_id) == user_id)).first()
    return int(row) if row is not None else None


@dataclass(frozen=True, slots=True)
class CandidatureDecisionSnapshot:
    """Projection légère d'une candidature pour le module `decisions` (Étape 9)."""

    id: int
    email: str
    nom_complet: str
    statut: str


def list_candidates_for_decision(
    session: Session,
    offre_id: int,
) -> list[CandidatureDecisionSnapshot]:
    """Retourne toutes les candidatures d'une offre pour la clôture de décision finale."""
    rows = session.exec(
        select(Candidature, Candidat)
        .join(Candidat, _col(Candidat.id) == _col(Candidature.candidat_id))
        .where(_col(Candidature.offre_id) == offre_id)
        .order_by(asc(_col(Candidature.id)))
    ).all()
    return [
        CandidatureDecisionSnapshot(
            id=_require_id(cand.id),
            email=candidat.email,
            nom_complet=f"{candidat.prenom} {candidat.nom}".strip(),
            statut=cand.statut,
        )
        for cand, candidat in rows
    ]


def update_candidature_statuses_from_decision(
    session: Session,
    *,
    offre_id: int,
    retained_ids: Sequence[int],
    rejected_ids: Sequence[int],
) -> None:
    """Met à jour les statuts `RETENUE` / `NON_RETENUE` dans la transaction de clôture."""
    retained_set = set(retained_ids)
    rejected_set = set(rejected_ids)
    target_ids = sorted(retained_set | rejected_set)
    if not target_ids:
        return

    rows = session.exec(
        select(Candidature).where(
            _col(Candidature.offre_id) == offre_id,
            _col(Candidature.id).in_(target_ids),
        )
    ).all()
    for cand in rows:
        cid = _require_id(cand.id)
        old_statut = cand.statut
        new_statut = (
            StatutCandidature.RETENUE.value
            if cid in retained_set
            else StatutCandidature.NON_RETENUE.value
        )
        if old_statut == new_statut:
            continue
        cand.statut = new_statut
        session.add(cand)
        session.add(
            CandidatureTransition(
                candidature_id=cid,
                de=old_statut,
                vers=new_statut,
                motif_id=None,
                commentaire="Statut mis à jour suite à la décision finale DRH/Manager.",
                actor_id=None,
                via_ia=False,
            )
        )
    session.flush()


def create_candidature_with_candidat(
    session: Session,
    *,
    offre_id: int,
    email: str,
    nom: str,
    prenom: str,
    telephone: str | None,
    canal_source: CanalSource,
    user_id: int | None,
    actor: ActorContext,
    audit_port: AuditPort,
) -> Candidature:
    """Crée (ou réutilise) un `Candidat` puis enregistre sa `Candidature` sur une offre."""
    normalized_email = email.strip().lower()
    candidat = session.exec(select(Candidat).where(Candidat.email == normalized_email)).first()
    if candidat is None:
        candidat = Candidat(
            user_id=user_id,
            email=normalized_email,
            nom=nom.strip(),
            prenom=prenom.strip(),
            telephone=telephone.strip() if telephone and telephone.strip() else None,
        )
        session.add(candidat)
        session.flush()
    else:
        if user_id is not None and candidat.user_id is None:
            candidat.user_id = user_id
        if telephone and telephone.strip() and not candidat.telephone:
            candidat.telephone = telephone.strip()
        session.add(candidat)
        session.flush()

    candidat_id = _require_id(candidat.id)
    existing = session.exec(
        select(Candidature).where(
            Candidature.candidat_id == candidat_id,
            Candidature.offre_id == offre_id,
        )
    ).first()
    if existing is not None:
        raise DuplicateCandidatureError(
            "Une candidature existe déjà pour cette adresse email sur cette offre."
        )

    candidature = Candidature(
        candidat_id=candidat_id,
        offre_id=offre_id,
        canal_source=canal_source.value,
        statut=StatutCandidature.RECUE.value,
    )
    session.add(candidature)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise DuplicateCandidatureError(
            "Une candidature existe déjà pour cette adresse email sur cette offre."
        ) from exc

    candidature_id = _require_id(candidature.id)
    audit_port.record_event(
        session,
        action="candidature.created",
        entity_type="candidature",
        entity_id=candidature_id,
        actor=actor,
        new_status=StatutCandidature.RECUE.value,
        offre_id=offre_id,
        metadata={"canal_source": canal_source.value},
    )
    session.commit()
    session.refresh(candidature)
    return candidature
