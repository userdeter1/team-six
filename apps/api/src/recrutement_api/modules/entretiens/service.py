"""Logique métier du module entretiens & disponibilités (Étape 7, RG-19 à RG-22).

Principes garantis :
- **RG-19** : chaque critère assigné à un évaluateur est vérifié sur `niveau >= 4`.
- **RG-20** : anti-chevauchement strict (`409 Conflict`) sur les disponibilités et sur
  les entretiens d'un même évaluateur, protégé par `pg_advisory_xact_lock` (verrouillage
  ordonné pour prévenir tout deadlock) + contrainte PostgreSQL `EXCLUDE USING gist`.
- **RG-21 (Option B)** : zéro saisie libre côté candidat ; uniquement `CONFIRMER`,
  `CHOISIR_PLAGE` (plage existante et active dans `proposed_slots`) ou `AUCUNE_PLAGE`
  (`REPORT_A_TRAITER`), authentifié par JWT candidat ou jeton email SHA-256 à usage unique.
- **RG-22 (Désistement & reprogrammation atomique)** : découpage propre des plages
  d'indisponibilité, bascule atomique des entretiens impactés en `REPORT_A_TRAITER`,
  révocation immédiate (`REVOQUEE`) des évaluateurs remplacés/désistés (synchronisée avec
  l'ABAC anti-faille Mehdi de `documents`), journalisation `audit_logs` et notifications.
"""

import hashlib
import secrets
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import column, func, table, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from recrutement_api.modules.audit import AuditActor, record_audit_event
from recrutement_api.modules.auth import EVALUATOR_ROLES, AuthenticatedUser, UserRole
from recrutement_api.modules.auth.service import list_active_users_by_ids
from recrutement_api.modules.candidatures import (
    CandidatureInterviewContext,
    StatutCandidature,
    get_candidature_interview_context,
    list_candidature_ids_by_scope,
    sync_candidature_status_from_entretien,
)
from recrutement_api.modules.demandes import (
    get_criteres_competence_map,
    list_manager_demande_ids,
)
from recrutement_api.modules.entretiens.errors import (
    EntretienConflictError,
    EntretienForbiddenError,
    EntretienNotFoundError,
    EntretienUnauthorizedError,
    EntretienValidationError,
)
from recrutement_api.modules.entretiens.models import (
    ACTIVE_ASSIGNMENT_STATUSES,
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
    utcnow,
)
from recrutement_api.modules.entretiens.ports import (
    InterviewNotificationEvent,
    NotificationPort,
    get_notification_port,
)
from recrutement_api.modules.entretiens.schemas import (
    MAX_OPTION_B_SLOTS,
    AnnulerEntretienRequest,
    AvailabilitySlotCreate,
    AvailabilitySlotListRead,
    AvailabilitySlotRead,
    CandidateResponseAction,
    CandidateResponseRequest,
    CandidateSlotTokenContextRead,
    CandidatureContraintesRead,
    ContrainteEntretienSummary,
    ContrainteSlotSummary,
    DesistementRequest,
    DesistementResponse,
    EntretienCreate,
    EntretienListRead,
    EntretienPreparationUpdate,
    EntretienRead,
    EntretienWithTokenRead,
    EvaluationAssignmentCreate,
    EvaluationAssignmentRead,
    ImpactedEntretienRead,
    PlanifiableCandidatureRead,
    ProposedSlotCreate,
    ProposedSlotRead,
    ReprogrammerEntretienRequest,
)
from recrutement_api.modules.offres import (
    get_offre_audit_context,
    get_offre_current_version_id,
    get_offre_notification_info,
    list_offre_ids_by_demande_ids,
)
from recrutement_api.modules.organisation import (
    ELIGIBLE_EVALUATOR_MIN_LEVEL,
    get_user_competence_levels,
    list_existing_competence_ids,
)

MAX_PAGE_SIZE = 100
DEFAULT_SLOT_TOKEN_TTL_HOURS = 72
_ADVISORY_LOCK_PREFIX = 0x454E54 << 32  # "ENT" << 32 (tient dans un int64 signé PostgreSQL)

INTERVIEW_MANAGER_ROLES: frozenset[UserRole] = frozenset(
    {UserRole.EVALUATEUR_INTERNE, UserRole.ADMIN}
)
AVAILABILITY_READ_ROLES: frozenset[UserRole] = frozenset(
    {
        UserRole.EVALUATEUR,
        UserRole.EVALUATEUR_INTERNE,
        UserRole.RECRUTEUR,
        UserRole.DRH,
        UserRole.ADMIN,
    }
)
FULL_INTERVIEW_READ_ROLES: frozenset[UserRole] = frozenset(
    {
        UserRole.EVALUATEUR_INTERNE,
        UserRole.RECRUTEUR,
        UserRole.DRH,
        UserRole.ADMIN,
    }
)
CONTRAINTES_INTERNAL_ROLES: frozenset[UserRole] = frozenset(
    {
        UserRole.EVALUATEUR_INTERNE,
        UserRole.RECRUTEUR,
        UserRole.DRH,
        UserRole.ADMIN,
    }
)


# ---------------------------------------------------------------------------
# Utilitaires internes
# ---------------------------------------------------------------------------


def _require_id(entity_id: int | None, label: str) -> int:
    if entity_id is None:
        raise RuntimeError(f"Identifiant manquant après persistance de '{label}'.")
    return entity_id


def _require_persisted_entretien(session: Session, entretien_id: int) -> Entretien:
    refreshed = session.get(Entretien, entretien_id)
    if refreshed is None:
        raise RuntimeError(f"Entretien {entretien_id} introuvable après persistance.")
    return refreshed


def _audit_actor(user: AuthenticatedUser) -> AuditActor:
    return AuditActor(user_id=user.id, role=user.role.value, email=user.email)


def _hash_slot_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _lock_evaluators(session: Session, evaluator_ids: Sequence[int]) -> None:
    """Acquiert des verrous transactionnels PostgreSQL en ordre croissant (anti-deadlock)."""
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for evaluator_id in sorted(set(evaluator_ids)):
        lock_key = _ADVISORY_LOCK_PREFIX | (int(evaluator_id) & 0xFFFFFFFF)
        session.connection().execute(
            text("SELECT pg_advisory_xact_lock(:lock_key)"),
            {"lock_key": lock_key},
        )


def _to_availability_read(slot: AvailabilitySlot) -> AvailabilitySlotRead:
    return AvailabilitySlotRead(
        id=_require_id(slot.id, "availability_slot"),
        user_id=slot.user_id,
        debut=slot.debut,
        fin=slot.fin,
        disponible=slot.disponible,
        created_at=slot.created_at,
    )


def _to_proposed_slot_read(slot: ProposedSlot) -> ProposedSlotRead:
    return ProposedSlotRead(
        id=_require_id(slot.id, "proposed_slot"),
        entretien_id=slot.entretien_id,
        debut=slot.debut,
        fin=slot.fin,
        statut=StatutProposedSlot(slot.statut),
        is_primary=slot.is_primary,
    )


def _to_assignment_read(
    assignment: EvaluationAssignment,
    *,
    hide_internal_questions: bool = False,
    evaluator_nom: str | None = None,
    evaluator_email: str | None = None,
) -> EvaluationAssignmentRead:
    return EvaluationAssignmentRead(
        id=_require_id(assignment.id, "evaluation_assignment"),
        entretien_id=assignment.entretien_id,
        evaluator_id=assignment.evaluator_id,
        evaluator_nom=evaluator_nom,
        evaluator_email=evaluator_email,
        critere_ids=list(assignment.critere_ids),
        questions_json=[] if hide_internal_questions else list(assignment.questions_json),
        status=EvaluationAssignmentStatus(assignment.status),
    )


_USERS_TBL = table(
    "users",
    column("id"),
    column("prenom"),
    column("nom"),
    column("email"),
)
_CANDIDATURES_TBL = table(
    "candidatures",
    column("id"),
    column("candidat_id"),
)
_CANDIDATS_TBL = table(
    "candidats",
    column("id"),
    column("prenom"),
    column("nom"),
)
_OFFRE_VERSIONS_TBL = table(
    "offre_versions",
    column("id"),
    column("intitule"),
)


def _hydrate_entretiens(
    session: Session,
    entretiens: Sequence[Entretien],
    *,
    hide_internal_questions: bool = False,
    meta_by_entretien: dict[int, tuple[str | None, str | None]] | None = None,
) -> list[EntretienRead]:
    """Hydrate créneaux, affectations et noms réels en exactement 2 requêtes SQL (zéro N+1)."""
    if not entretiens:
        return []

    entretien_ids = [_require_id(item.id, "entretien") for item in entretiens]

    slots_rows = session.exec(
        select(ProposedSlot)
        .where(col(ProposedSlot.entretien_id).in_(entretien_ids))
        .order_by(
            col(ProposedSlot.is_primary).desc(),
            col(ProposedSlot.debut).asc(),
            col(ProposedSlot.id).asc(),
        )
    ).all()
    slots_by_entretien: dict[int, list[ProposedSlotRead]] = defaultdict(list)
    for slot in slots_rows:
        slots_by_entretien[slot.entretien_id].append(_to_proposed_slot_read(slot))

    assignment_join_rows = session.exec(
        select(
            EvaluationAssignment,
            _USERS_TBL.c.prenom,
            _USERS_TBL.c.nom,
            _USERS_TBL.c.email,
        )
        .outerjoin(_USERS_TBL, col(EvaluationAssignment.evaluator_id) == _USERS_TBL.c.id)
        .where(col(EvaluationAssignment.entretien_id).in_(entretien_ids))
        .order_by(col(EvaluationAssignment.id).asc())
    ).all()

    assignments_by_entretien: dict[int, list[EvaluationAssignmentRead]] = defaultdict(list)
    for assignment, ev_prenom, ev_nom, ev_email in assignment_join_rows:
        full_ev = f"{ev_prenom or ''} {ev_nom or ''}".strip() or None
        assignments_by_entretien[assignment.entretien_id].append(
            _to_assignment_read(
                assignment,
                hide_internal_questions=hide_internal_questions,
                evaluator_nom=full_ev,
                evaluator_email=str(ev_email) if ev_email else None,
            )
        )

    results: list[EntretienRead] = []
    for item in entretiens:
        eid = _require_id(item.id, "entretien")
        cand_nom, offre_titre = (
            meta_by_entretien.get(eid, (None, None))
            if meta_by_entretien is not None
            else (None, None)
        )
        results.append(
            EntretienRead(
                id=eid,
                candidature_id=item.candidature_id,
                candidat_nom=cand_nom,
                offre_id=item.offre_id,
                offre_titre=offre_titre,
                offre_version_id=item.offre_version_id,
                type=TypeEntretien(item.type),
                duree_minutes=item.duree_minutes,
                modalite=ModaliteEntretien(item.modalite),
                lieu_ou_lien=item.lieu_ou_lien,
                debut=item.debut,
                fin=item.fin,
                statut=StatutEntretien(item.statut),
                consignes_candidat=item.consignes_candidat,
                commentaire_candidat=item.commentaire_candidat,
                organise_par=item.organise_par,
                created_at=item.created_at,
                proposed_slots=slots_by_entretien.get(eid, []),
                assignments=assignments_by_entretien.get(eid, []),
            )
        )
    return results


def list_planifiable_candidatures(
    session: Session,
    current_user: AuthenticatedUser,
    *,
    offre_id: int | None = None,
) -> list[PlanifiableCandidatureRead]:
    """Liste les candidatures actives planifiables pour le formulaire de l'évaluateur interne."""
    if current_user.role not in FULL_INTERVIEW_READ_ROLES:
        raise EntretienForbiddenError(
            "Votre rôle ne permet pas d'accéder aux candidatures planifiables.",
            code="ROLE_FORBIDDEN",
        )
    from recrutement_api.modules.candidatures.service import list_offre_candidatures
    from recrutement_api.modules.offres.service import list_offres

    offres_page = list_offres(session, current_user, limit=50, offset=0)
    target_offres = (
        [o for o in offres_page.items if o.id == offre_id]
        if offre_id is not None
        else list(offres_page.items)
    )
    excluded_statuts = {"ECARTEE", "NON_RETENUE", "RETENUE"}
    results: list[PlanifiableCandidatureRead] = []
    for offre in target_offres:
        try:
            cands = list_offre_candidatures(session, offre_id=offre.id, page=1, page_size=100)
        except Exception as exc:
            _ = exc
            continue
        for c in cands.items:
            if c.statut.value in excluded_statuts:
                continue
            full_name = f"{c.candidat.prenom} {c.candidat.nom}".strip() or c.candidat.email
            results.append(
                PlanifiableCandidatureRead(
                    candidature_id=c.id,
                    offre_id=offre.id,
                    offre_titre=offre.intitule_courant,
                    candidat_nom=full_name,
                    candidat_email=c.candidat.email,
                    statut=c.statut.value,
                )
            )
    return results


def _validate_evaluators_and_competences(
    session: Session,
    assignments: Sequence[EvaluationAssignmentCreate],
) -> None:
    """Vérifie RG-19 : évaluateurs actifs autorisés et compétences niveau >= 4 par critère."""
    evaluator_ids = [item.evaluator_id for item in assignments]
    active_evaluators = list_active_users_by_ids(
        session,
        evaluator_ids,
        roles=list(EVALUATOR_ROLES),
    )
    active_ids = {u.id for u in active_evaluators}
    missing = [uid for uid in evaluator_ids if uid not in active_ids]
    if missing:
        raise EntretienValidationError(
            f"Évaluateur(s) introuvable(s), inactif(s) ou rôle non autorisé : {missing}.",
            code="INVALID_EVALUATOR",
            field="assignments",
            details={"invalid_evaluator_ids": missing},
        )

    all_critere_ids = sorted({cid for item in assignments for cid in item.critere_ids})
    if not all_critere_ids:
        return

    critere_to_competence = get_criteres_competence_map(session, all_critere_ids)
    unresolved_ids = [cid for cid in all_critere_ids if cid not in critere_to_competence]
    direct_competence_ids = list_existing_competence_ids(session, unresolved_ids)
    levels_by_user = get_user_competence_levels(session, evaluator_ids)

    for assignment in assignments:
        user_levels = levels_by_user.get(assignment.evaluator_id, {})
        for critere_id in assignment.critere_ids:
            competence_id: int | None
            if critere_id in critere_to_competence:
                competence_id = critere_to_competence[critere_id]
            elif critere_id in direct_competence_ids:
                competence_id = critere_id
            else:
                raise EntretienValidationError(
                    f"Critère ou compétence {critere_id} introuvable.",
                    code="CRITERE_NOT_FOUND",
                    field="assignments",
                    details={"critere_id": critere_id},
                )

            if competence_id is None:
                continue

            niveau = user_levels.get(competence_id, 0)
            if niveau < ELIGIBLE_EVALUATOR_MIN_LEVEL:
                raise EntretienValidationError(
                    f"RG-19 : l'évaluateur {assignment.evaluator_id} ne possède pas la compétence "
                    f"requise (competence_id={competence_id}, niveau={niveau} < "
                    f"{ELIGIBLE_EVALUATOR_MIN_LEVEL}) pour le critère {critere_id}.",
                    code="EVALUATOR_COMPETENCE_INSUFFICIENT",
                    field="assignments",
                    details={
                        "evaluator_id": assignment.evaluator_id,
                        "critere_id": critere_id,
                        "competence_id": competence_id,
                        "niveau": niveau,
                        "niveau_requis": ELIGIBLE_EVALUATOR_MIN_LEVEL,
                    },
                )


def _assert_no_evaluator_conflict(
    session: Session,
    *,
    evaluator_ids: Sequence[int],
    debut: datetime,
    fin: datetime,
    exclude_entretien_id: int | None = None,
) -> None:
    """Vérifie RG-20 : aucun chevauchement d'entretien ni d'indisponibilité déclarée (409)."""
    unique_ids = sorted(set(evaluator_ids))
    if not unique_ids:
        return

    active_status_values = [item.value for item in ACTIVE_ASSIGNMENT_STATUSES]
    conflict_stmt = (
        select(EvaluationAssignment.evaluator_id, Entretien.id, Entretien.debut, Entretien.fin)
        .join(Entretien, col(EvaluationAssignment.entretien_id) == col(Entretien.id))
        .where(
            col(EvaluationAssignment.evaluator_id).in_(unique_ids),
            col(EvaluationAssignment.status).in_(active_status_values),
            col(Entretien.statut) != StatutEntretien.ANNULE.value,
            col(Entretien.debut) < fin,
            col(Entretien.fin) > debut,
        )
    )
    if exclude_entretien_id is not None:
        conflict_stmt = conflict_stmt.where(col(Entretien.id) != exclude_entretien_id)

    conflict = session.exec(conflict_stmt).first()
    if conflict is not None:
        eval_id, other_eid, other_debut, other_fin = conflict
        raise EntretienConflictError(
            f"RG-20 : conflit d'horaire pour l'évaluateur {eval_id} avec l'entretien #{other_eid}.",
            code="EVALUATOR_SCHEDULE_CONFLICT",
            field="debut",
            details={
                "evaluator_id": eval_id,
                "conflicting_entretien_id": other_eid,
                "conflicting_debut": other_debut.isoformat(),
                "conflicting_fin": other_fin.isoformat(),
            },
        )

    unavail = session.exec(
        select(AvailabilitySlot)
        .where(
            col(AvailabilitySlot.user_id).in_(unique_ids),
            col(AvailabilitySlot.disponible).is_(False),
            col(AvailabilitySlot.debut) < fin,
            col(AvailabilitySlot.fin) > debut,
        )
        .order_by(col(AvailabilitySlot.debut).asc())
    ).first()
    if unavail is not None:
        raise EntretienConflictError(
            f"L'évaluateur {unavail.user_id} a déclaré une indisponibilité sur ce créneau.",
            code="EVALUATOR_UNAVAILABLE",
            field="debut",
            details={
                "evaluator_id": unavail.user_id,
                "unavailability_slot_id": unavail.id,
                "debut": unavail.debut.isoformat(),
                "fin": unavail.fin.isoformat(),
            },
        )


def _intersect_interval_sets(
    sets: Sequence[list[tuple[datetime, datetime]]],
) -> list[tuple[datetime, datetime]]:
    """Calcule l'intersection de plusieurs listes de plages `[debut, fin)`."""
    if not sets:
        return []
    current = sorted(sets[0])
    for other in sets[1:]:
        nxt: list[tuple[datetime, datetime]] = []
        for s1, e1 in current:
            for s2, e2 in other:
                start = max(s1, s2)
                end = min(e1, e2)
                if end > start:
                    nxt.append((start, end))
        current = sorted(nxt)
        if not current:
            break
    return current


def _subtract_intervals(
    windows: Sequence[tuple[datetime, datetime]],
    blocked: Sequence[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    """Retranche une liste de plages occupées d'une liste de plages disponibles."""
    remaining = list(windows)
    for b_start, b_end in blocked:
        updated: list[tuple[datetime, datetime]] = []
        for w_start, w_end in remaining:
            if b_end <= w_start or b_start >= w_end:
                updated.append((w_start, w_end))
            else:
                if b_start > w_start:
                    updated.append((w_start, b_start))
                if b_end < w_end:
                    updated.append((b_end, w_end))
        remaining = updated
        if not remaining:
            break
    return sorted(remaining)


def generate_proposed_slots(
    session: Session,
    *,
    evaluator_ids: Sequence[int],
    duree_minutes: int,
    primary_debut: datetime,
    primary_fin: datetime,
    max_slots: int = MAX_OPTION_B_SLOTS,
    exclude_entretien_id: int | None = None,
) -> list[tuple[datetime, datetime, bool]]:
    """Génère automatiquement jusqu'à `max_slots` (2 à 4) plages Option B sans conflit.

    Utilisable aussi bien par `create_entretien` / `reprogrammer_entretien` que par l'Agent A7.
    """
    result: list[tuple[datetime, datetime, bool]] = [(primary_debut, primary_fin, True)]
    unique_ids = sorted(set(evaluator_ids))
    if not unique_ids or max_slots <= 1:
        return result

    window_start = primary_debut - timedelta(days=1)
    window_end = primary_debut + timedelta(days=14)

    avail_rows = session.exec(
        select(AvailabilitySlot)
        .where(
            col(AvailabilitySlot.user_id).in_(unique_ids),
            col(AvailabilitySlot.disponible).is_(True),
            col(AvailabilitySlot.fin) > window_start,
            col(AvailabilitySlot.debut) < window_end,
        )
        .order_by(col(AvailabilitySlot.debut).asc())
    ).all()

    by_user: dict[int, list[tuple[datetime, datetime]]] = {uid: [] for uid in unique_ids}
    for row in avail_rows:
        by_user[row.user_id].append((row.debut, row.fin))

    common_windows = _intersect_interval_sets([by_user[uid] for uid in unique_ids])
    if not common_windows:
        return result

    # Exclut les entretiens actifs existants et le créneau principal.
    active_status_values = [item.value for item in ACTIVE_ASSIGNMENT_STATUSES]
    busy_stmt = (
        select(Entretien.debut, Entretien.fin)
        .join(EvaluationAssignment, col(EvaluationAssignment.entretien_id) == col(Entretien.id))
        .where(
            col(EvaluationAssignment.evaluator_id).in_(unique_ids),
            col(EvaluationAssignment.status).in_(active_status_values),
            col(Entretien.statut) != StatutEntretien.ANNULE.value,
            col(Entretien.fin) > window_start,
            col(Entretien.debut) < window_end,
        )
    )
    if exclude_entretien_id is not None:
        busy_stmt = busy_stmt.where(col(Entretien.id) != exclude_entretien_id)

    blocked: list[tuple[datetime, datetime]] = [(primary_debut, primary_fin)]
    blocked.extend((b_start, b_end) for b_start, b_end in session.exec(busy_stmt).all())

    free_windows = _subtract_intervals(common_windows, blocked)
    duration = timedelta(minutes=duree_minutes)

    for w_start, w_end in free_windows:
        cursor = w_start
        while cursor + duration <= w_end and len(result) < max_slots:
            result.append((cursor, cursor + duration, False))
            cursor = cursor + duration
        if len(result) >= max_slots:
            break

    return result


def _prepare_proposed_slots(
    session: Session,
    *,
    evaluator_ids: Sequence[int],
    duree_minutes: int,
    primary_debut: datetime,
    primary_fin: datetime,
    explicit_slots: Sequence[ProposedSlotCreate] | None,
    auto_generate_slots: bool,
    exclude_entretien_id: int | None = None,
) -> list[tuple[datetime, datetime, bool]]:
    """Construit et valide la liste finale de plages Option B (max 4, sans chevauchement)."""
    if explicit_slots:
        normalized: list[tuple[datetime, datetime, bool]] = []
        primary_found = False
        for slot in explicit_slots:
            is_primary = slot.debut == primary_debut and slot.fin == primary_fin
            if is_primary:
                primary_found = True
            normalized.append((slot.debut, slot.fin, is_primary))

        if not primary_found:
            normalized.insert(0, (primary_debut, primary_fin, True))

        if len(normalized) > MAX_OPTION_B_SLOTS:
            raise EntretienValidationError(
                f"Option B : au plus {MAX_OPTION_B_SLOTS} plages proposées (principale incluse).",
                code="TOO_MANY_PROPOSED_SLOTS",
                field="proposed_slots",
            )

        sorted_slots = sorted(normalized, key=lambda item: (item[0], item[1]))
        for idx in range(len(sorted_slots) - 1):
            if sorted_slots[idx][1] > sorted_slots[idx + 1][0]:
                raise EntretienValidationError(
                    "Les plages proposées pour un même entretien ne doivent pas se chevaucher.",
                    code="PROPOSED_SLOTS_OVERLAP",
                    field="proposed_slots",
                )

        # Garantit qu'aucune plage proposée n'entre en conflit avec les évaluateurs (RG-20).
        for slot_debut, slot_fin, _ in normalized:
            _assert_no_evaluator_conflict(
                session,
                evaluator_ids=evaluator_ids,
                debut=slot_debut,
                fin=slot_fin,
                exclude_entretien_id=exclude_entretien_id,
            )
        return normalized

    if auto_generate_slots:
        return generate_proposed_slots(
            session,
            evaluator_ids=evaluator_ids,
            duree_minutes=duree_minutes,
            primary_debut=primary_debut,
            primary_fin=primary_fin,
            max_slots=MAX_OPTION_B_SLOTS,
            exclude_entretien_id=exclude_entretien_id,
        )

    return [(primary_debut, primary_fin, True)]


def _issue_candidate_slot_token(
    session: Session,
    *,
    entretien_id: int,
    candidat_id: int,
    ttl_hours: int = DEFAULT_SLOT_TOKEN_TTL_HOURS,
) -> tuple[str, datetime]:
    """Génère un jeton sécurisé à usage unique et ne persiste que son empreinte SHA-256."""
    raw_token = secrets.token_urlsafe(32)
    expires_at = utcnow() + timedelta(hours=ttl_hours)
    row = CandidateSlotToken(
        entretien_id=entretien_id,
        candidat_id=candidat_id,
        token_hash=_hash_slot_token(raw_token),
        expires_at=expires_at,
        used_at=None,
    )
    session.add(row)
    session.flush()
    return raw_token, expires_at


def _invalidate_active_slot_tokens(session: Session, entretien_id: int) -> None:
    """Invalide tous les jetons non utilisés précédents lors d'une reprogrammation ou annulation."""
    now = utcnow()
    rows = session.exec(
        select(CandidateSlotToken).where(
            CandidateSlotToken.entretien_id == entretien_id,
            col(CandidateSlotToken.used_at).is_(None),
            col(CandidateSlotToken.expires_at) > now,
        )
    ).all()
    for token_row in rows:
        token_row.expires_at = now
        session.add(token_row)


def _require_candidature_context(
    session: Session,
    candidature_id: int,
) -> CandidatureInterviewContext:
    ctx = get_candidature_interview_context(session, candidature_id)
    if ctx is None:
        raise EntretienNotFoundError(
            f"Candidature {candidature_id} introuvable.",
            code="CANDIDATURE_NOT_FOUND",
        )
    return ctx


def _ensure_entretien_read_access(
    session: Session,
    user: AuthenticatedUser,
    entretien: Entretien,
    assignments: Sequence[EvaluationAssignment],
) -> None:
    """Vérifie le cloisonnement RBAC/ABAC en lecture sur un entretien (RG-24 / RG-31)."""
    if user.role in FULL_INTERVIEW_READ_ROLES:
        return

    if user.role == UserRole.EVALUATEUR:
        if any(a.evaluator_id == user.id for a in assignments):
            return
        raise EntretienForbiddenError(
            "Accès interdit : cet entretien ne vous est pas assigné.",
            code="INTERVIEW_OUT_OF_SCOPE",
        )

    if user.role == UserRole.CANDIDAT:
        ctx = get_candidature_interview_context(session, entretien.candidature_id)
        if ctx is not None and ctx.candidat_user_id == user.id:
            return
        raise EntretienForbiddenError(
            "Accès interdit : cet entretien ne correspond pas à vos candidatures.",
            code="INTERVIEW_OUT_OF_SCOPE",
        )

    if user.role == UserRole.MANAGER:
        demande_ids = list_manager_demande_ids(session, user.id)
        allowed_offre_ids = set(list_offre_ids_by_demande_ids(session, demande_ids))
        if entretien.offre_id is not None and entretien.offre_id in allowed_offre_ids:
            return
        raise EntretienForbiddenError(
            "Accès interdit : cet entretien n'appartient pas à vos demandes.",
            code="INTERVIEW_OUT_OF_SCOPE",
        )

    raise EntretienForbiddenError()


# ---------------------------------------------------------------------------
# 1. Disponibilités (`/api/disponibilites`)
# ---------------------------------------------------------------------------


def create_disponibilite(
    session: Session,
    current_user: AuthenticatedUser,
    payload: AvailabilitySlotCreate,
) -> AvailabilitySlotRead:
    """Déclare une plage de disponibilité (ou d'indisponibilité) sans chevauchement (RG-20)."""
    if current_user.role == UserRole.EVALUATEUR:
        target_user_id = current_user.id
        if payload.user_id is not None and payload.user_id != current_user.id:
            raise EntretienForbiddenError(
                "Un évaluateur ne peut déclarer que ses propres disponibilités.",
                code="AVAILABILITY_OTHER_USER_FORBIDDEN",
            )
    elif current_user.role in INTERVIEW_MANAGER_ROLES:
        target_user_id = payload.user_id if payload.user_id is not None else current_user.id
        if target_user_id != current_user.id:
            users = list_active_users_by_ids(
                session,
                [target_user_id],
                roles=list(EVALUATOR_ROLES),
            )
            if not users:
                raise EntretienValidationError(
                    f"Évaluateur {target_user_id} introuvable ou inactif.",
                    code="INVALID_EVALUATOR",
                    field="user_id",
                )
    else:
        raise EntretienForbiddenError(
            "Votre rôle ne permet pas de déclarer des disponibilités.",
            code="ROLE_FORBIDDEN",
        )

    try:
        _lock_evaluators(session, [target_user_id])

        overlapping = session.exec(
            select(AvailabilitySlot).where(
                AvailabilitySlot.user_id == target_user_id,
                col(AvailabilitySlot.debut) < payload.fin,
                col(AvailabilitySlot.fin) > payload.debut,
            )
        ).first()
        if overlapping is not None:
            raise EntretienConflictError(
                "RG-20 : cette plage chevauche une disponibilité déjà déclarée "
                "pour cet évaluateur.",
                code="AVAILABILITY_OVERLAP",
                field="debut",
                details={
                    "conflicting_slot_id": overlapping.id,
                    "debut": overlapping.debut.isoformat(),
                    "fin": overlapping.fin.isoformat(),
                },
            )

        slot = AvailabilitySlot(
            user_id=target_user_id,
            debut=payload.debut,
            fin=payload.fin,
            disponible=payload.disponible,
        )
        session.add(slot)
        session.flush()
        slot_id = _require_id(slot.id, "availability_slot")

        record_audit_event(
            session,
            action="disponibilite.creee",
            entity_type="availability_slot",
            entity_id=slot_id,
            actor=_audit_actor(current_user),
            new_status="DISPONIBLE" if slot.disponible else "INDISPONIBLE",
            metadata={
                "user_id": target_user_id,
                "debut": slot.debut.isoformat(),
                "fin": slot.fin.isoformat(),
                "disponible": slot.disponible,
            },
        )
        session.commit()
        session.refresh(slot)
    except IntegrityError as exc:
        session.rollback()
        raise EntretienConflictError(
            "RG-20 : chevauchement de disponibilité détecté par PostgreSQL.",
            code="AVAILABILITY_OVERLAP",
            field="debut",
        ) from exc
    except Exception:
        session.rollback()
        raise

    return _to_availability_read(slot)


def list_disponibilites(
    session: Session,
    current_user: AuthenticatedUser,
    *,
    user_id: int | None = None,
    debut: datetime | None = None,
    fin: datetime | None = None,
    disponible: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> AvailabilitySlotListRead:
    """Liste paginée des disponibilités (utilisée par le calendrier et l'Agent A7)."""
    if current_user.role not in AVAILABILITY_READ_ROLES:
        raise EntretienForbiddenError(
            "Votre rôle ne permet pas de consulter les disponibilités.",
            code="ROLE_FORBIDDEN",
        )

    bounded_limit = max(1, min(limit, MAX_PAGE_SIZE))
    bounded_offset = max(0, offset)

    conditions: list[Any] = []
    if current_user.role == UserRole.EVALUATEUR:
        if user_id is not None and user_id != current_user.id:
            raise EntretienForbiddenError(
                "Un évaluateur ne peut consulter que ses propres disponibilités.",
                code="AVAILABILITY_OTHER_USER_FORBIDDEN",
            )
        conditions.append(AvailabilitySlot.user_id == current_user.id)
    elif user_id is not None:
        conditions.append(AvailabilitySlot.user_id == user_id)

    if debut is not None:
        debut_utc = debut.astimezone(UTC) if debut.tzinfo else debut.replace(tzinfo=UTC)
        conditions.append(col(AvailabilitySlot.fin) > debut_utc)
    if fin is not None:
        fin_utc = fin.astimezone(UTC) if fin.tzinfo else fin.replace(tzinfo=UTC)
        conditions.append(col(AvailabilitySlot.debut) < fin_utc)
    if disponible is not None:
        conditions.append(col(AvailabilitySlot.disponible).is_(disponible))

    total = int(
        session.exec(select(func.count()).select_from(AvailabilitySlot).where(*conditions)).one()
    )
    rows = session.exec(
        select(AvailabilitySlot)
        .where(*conditions)
        .order_by(col(AvailabilitySlot.debut).asc(), col(AvailabilitySlot.id).asc())
        .offset(bounded_offset)
        .limit(bounded_limit)
    ).all()

    return AvailabilitySlotListRead(
        items=[_to_availability_read(row) for row in rows],
        total=total,
        limit=bounded_limit,
        offset=bounded_offset,
    )


def delete_disponibilite(
    session: Session,
    current_user: AuthenticatedUser,
    slot_id: int,
) -> None:
    """Supprime une plage de disponibilité (propriétaire ou évaluateur interne/admin)."""
    if current_user.role not in (INTERVIEW_MANAGER_ROLES | {UserRole.EVALUATEUR}):
        raise EntretienForbiddenError(
            "Votre rôle ne permet pas de supprimer une disponibilité.",
            code="ROLE_FORBIDDEN",
        )

    slot = session.get(AvailabilitySlot, slot_id)
    if slot is None:
        raise EntretienNotFoundError(
            f"Disponibilité {slot_id} introuvable.",
            code="AVAILABILITY_NOT_FOUND",
        )

    if current_user.role == UserRole.EVALUATEUR and slot.user_id != current_user.id:
        raise EntretienForbiddenError(
            "Accès interdit : vous ne pouvez supprimer que vos propres disponibilités.",
            code="AVAILABILITY_OTHER_USER_FORBIDDEN",
        )

    try:
        record_audit_event(
            session,
            action="disponibilite.supprimee",
            entity_type="availability_slot",
            entity_id=slot_id,
            actor=_audit_actor(current_user),
            old_status="DISPONIBLE" if slot.disponible else "INDISPONIBLE",
            metadata={
                "user_id": slot.user_id,
                "debut": slot.debut.isoformat(),
                "fin": slot.fin.isoformat(),
            },
        )
        session.delete(slot)
        session.commit()
    except Exception:
        session.rollback()
        raise


# ---------------------------------------------------------------------------
# 2. Création, lecture & préparation d'entretiens (`/api/entretiens`)
# ---------------------------------------------------------------------------


def create_entretien(
    session: Session,
    current_user: AuthenticatedUser,
    payload: EntretienCreate,
    *,
    notification_port: NotificationPort | None = None,
) -> EntretienWithTokenRead:
    """Planifie un entretien sans conflit (RG-19, RG-20) avec plages Option B et jeton email."""
    if current_user.role not in INTERVIEW_MANAGER_ROLES:
        raise EntretienForbiddenError(
            "Seul l'évaluateur interne (ou un administrateur) peut planifier un entretien.",
            code="ROLE_FORBIDDEN",
        )

    ctx = _require_candidature_context(session, payload.candidature_id)
    notifier = notification_port or get_notification_port()
    evaluator_ids = [item.evaluator_id for item in payload.assignments]

    # RG-19 : validation des évaluateurs et de leurs compétences (niveau >= 4).
    _validate_evaluators_and_competences(session, payload.assignments)

    offre_version_id = payload.offre_version_id
    if offre_version_id is None:
        resolved = get_offre_current_version_id(session, ctx.offre_id)
        offre_version_id = resolved if resolved is not None else 1

    demande_id, _ = get_offre_audit_context(session, ctx.offre_id)
    duree_minutes = (
        payload.duree_minutes
        if payload.duree_minutes is not None
        else int((payload.fin - payload.debut).total_seconds() // 60)
    )

    try:
        # RG-20 : verrouillage ordonné + détection de conflit horaire.
        _lock_evaluators(session, evaluator_ids)
        _assert_no_evaluator_conflict(
            session,
            evaluator_ids=evaluator_ids,
            debut=payload.debut,
            fin=payload.fin,
        )

        slots_to_create = _prepare_proposed_slots(
            session,
            evaluator_ids=evaluator_ids,
            duree_minutes=duree_minutes,
            primary_debut=payload.debut,
            primary_fin=payload.fin,
            explicit_slots=payload.proposed_slots,
            auto_generate_slots=payload.auto_generate_slots,
        )

        entretien = Entretien(
            candidature_id=payload.candidature_id,
            offre_id=ctx.offre_id,
            offre_version_id=offre_version_id,
            type=payload.type.value,
            duree_minutes=duree_minutes,
            modalite=payload.modalite.value,
            lieu_ou_lien=payload.lieu_ou_lien,
            debut=payload.debut,
            fin=payload.fin,
            statut=StatutEntretien.PROPOSE.value,
            consignes_candidat=payload.consignes_candidat,
            organise_par=current_user.id,
        )
        session.add(entretien)
        session.flush()
        entretien_id = _require_id(entretien.id, "entretien")

        for slot_debut, slot_fin, is_primary in slots_to_create:
            session.add(
                ProposedSlot(
                    entretien_id=entretien_id,
                    debut=slot_debut,
                    fin=slot_fin,
                    statut=StatutProposedSlot.PROPOSE.value,
                    is_primary=is_primary,
                )
            )

        for assignment_in in payload.assignments:
            session.add(
                EvaluationAssignment(
                    entretien_id=entretien_id,
                    evaluator_id=assignment_in.evaluator_id,
                    critere_ids=list(assignment_in.critere_ids),
                    questions_json=list(assignment_in.questions_json),
                    status=EvaluationAssignmentStatus.ASSIGNEE.value,
                )
            )

        raw_token, token_expires_at = _issue_candidate_slot_token(
            session,
            entretien_id=entretien_id,
            candidat_id=ctx.candidat_id,
            ttl_hours=payload.token_ttl_hours,
        )

        sync_candidature_status_from_entretien(
            session,
            candidature_id=payload.candidature_id,
            target_status=StatutCandidature.ENTRETIEN_PLANIFIE,
            actor_id=current_user.id,
            commentaire=f"Entretien #{entretien_id} proposé ({payload.type.value}).",
            via_ia=payload.via_ia,
        )

        record_audit_event(
            session,
            action="entretien.cree",
            entity_type="entretien",
            entity_id=entretien_id,
            actor=_audit_actor(current_user),
            new_status=StatutEntretien.PROPOSE.value,
            demande_id=demande_id,
            offre_id=ctx.offre_id,
            via_ia=payload.via_ia,
            metadata={
                "candidature_id": payload.candidature_id,
                "offre_version_id": offre_version_id,
                "type": payload.type.value,
                "debut": payload.debut.isoformat(),
                "fin": payload.fin.isoformat(),
                "evaluator_ids": evaluator_ids,
                "proposed_slots_count": len(slots_to_create),
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    notifier.send(
        InterviewNotificationEvent(
            event_type="entretien.convocation",
            entretien_id=entretien_id,
            candidature_id=payload.candidature_id,
            offre_id=ctx.offre_id,
            candidat_email=ctx.candidat_email,
            evaluator_ids=tuple(evaluator_ids),
            organise_par=current_user.id,
            new_debut=payload.debut,
            new_fin=payload.fin,
            candidate_token=raw_token,
        )
    )

    refreshed = _require_persisted_entretien(session, entretien_id)
    detail = _hydrate_entretiens(session, [refreshed])[0]
    return EntretienWithTokenRead(
        **detail.model_dump(),
        candidate_slot_token=raw_token,
        candidate_slot_token_expires_at=token_expires_at,
    )


def list_entretiens(
    session: Session,
    current_user: AuthenticatedUser,
    *,
    offre_id: int | None = None,
    evaluateur_id: int | None = None,
    candidature_id: int | None = None,
    target_date: date | None = None,
    statut: StatutEntretien | None = None,
    limit: int = 50,
    offset: int = 0,
) -> EntretienListRead:
    """Liste paginée et cloisonnée des entretiens (4 requêtes SQL max, zéro N+1)."""
    bounded_limit = max(1, min(limit, MAX_PAGE_SIZE))
    bounded_offset = max(0, offset)

    conditions: list[Any] = []
    hide_questions = current_user.role == UserRole.CANDIDAT

    if current_user.role in FULL_INTERVIEW_READ_ROLES:
        pass
    elif current_user.role == UserRole.EVALUATEUR:
        if evaluateur_id is not None and evaluateur_id != current_user.id:
            raise EntretienForbiddenError(
                "Un évaluateur ne peut consulter que ses propres entretiens.",
                code="INTERVIEW_OTHER_EVALUATOR_FORBIDDEN",
            )
        evaluateur_id = current_user.id
    elif current_user.role == UserRole.CANDIDAT:
        own_candidature_ids = list_candidature_ids_by_scope(
            session,
            candidat_user_id=current_user.id,
        )
        if not own_candidature_ids:
            return EntretienListRead(items=[], total=0, limit=bounded_limit, offset=bounded_offset)
        conditions.append(col(Entretien.candidature_id).in_(own_candidature_ids))
    elif current_user.role == UserRole.MANAGER:
        demande_ids = list_manager_demande_ids(session, current_user.id)
        allowed_offre_ids = list_offre_ids_by_demande_ids(session, demande_ids)
        if not allowed_offre_ids:
            return EntretienListRead(items=[], total=0, limit=bounded_limit, offset=bounded_offset)
        conditions.append(col(Entretien.offre_id).in_(allowed_offre_ids))
    else:
        raise EntretienForbiddenError()

    if offre_id is not None:
        conditions.append(Entretien.offre_id == offre_id)
    if candidature_id is not None:
        conditions.append(Entretien.candidature_id == candidature_id)
    if statut is not None:
        conditions.append(Entretien.statut == statut.value)
    if target_date is not None:
        day_start = datetime(
            target_date.year,
            target_date.month,
            target_date.day,
            tzinfo=UTC,
        )
        day_end = day_start + timedelta(days=1)
        conditions.append(col(Entretien.debut) < day_end)
        conditions.append(col(Entretien.fin) > day_start)

    if evaluateur_id is not None:
        assigned_subquery = (
            select(EvaluationAssignment.entretien_id)
            .where(EvaluationAssignment.evaluator_id == evaluateur_id)
            .distinct()
        )
        conditions.append(col(Entretien.id).in_(assigned_subquery))

    total = int(session.exec(select(func.count()).select_from(Entretien).where(*conditions)).one())
    if total == 0:
        return EntretienListRead(items=[], total=0, limit=bounded_limit, offset=bounded_offset)

    joined_rows = session.exec(
        select(
            Entretien,
            _CANDIDATS_TBL.c.prenom,
            _CANDIDATS_TBL.c.nom,
            _OFFRE_VERSIONS_TBL.c.intitule,
        )
        .outerjoin(_CANDIDATURES_TBL, col(Entretien.candidature_id) == _CANDIDATURES_TBL.c.id)
        .outerjoin(_CANDIDATS_TBL, _CANDIDATURES_TBL.c.candidat_id == _CANDIDATS_TBL.c.id)
        .outerjoin(
            _OFFRE_VERSIONS_TBL,
            col(Entretien.offre_version_id) == _OFFRE_VERSIONS_TBL.c.id,
        )
        .where(*conditions)
        .order_by(col(Entretien.debut).asc(), col(Entretien.id).asc())
        .offset(bounded_offset)
        .limit(bounded_limit)
    ).all()

    rows: list[Entretien] = []
    meta_by_entretien: dict[int, tuple[str | None, str | None]] = {}
    for ent, cand_prenom, cand_nom, offre_intitule in joined_rows:
        rows.append(ent)
        eid = _require_id(ent.id, "entretien")
        full_cand = f"{cand_prenom or ''} {cand_nom or ''}".strip() or None
        meta_by_entretien[eid] = (full_cand, str(offre_intitule) if offre_intitule else None)

    items = _hydrate_entretiens(
        session,
        rows,
        hide_internal_questions=hide_questions,
        meta_by_entretien=meta_by_entretien,
    )
    return EntretienListRead(
        items=items,
        total=total,
        limit=bounded_limit,
        offset=bounded_offset,
    )


def get_entretien_detail(
    session: Session,
    current_user: AuthenticatedUser,
    entretien_id: int,
) -> EntretienRead:
    """Retourne le détail d'un entretien après contrôle RBAC/ABAC."""
    entretien = session.get(Entretien, entretien_id)
    if entretien is None:
        raise EntretienNotFoundError(
            f"Entretien {entretien_id} introuvable.",
            code="INTERVIEW_NOT_FOUND",
        )

    assignments = session.exec(
        select(EvaluationAssignment).where(EvaluationAssignment.entretien_id == entretien_id)
    ).all()
    _ensure_entretien_read_access(session, current_user, entretien, assignments)

    return _hydrate_entretiens(
        session,
        [entretien],
        hide_internal_questions=(current_user.role == UserRole.CANDIDAT),
    )[0]


def get_entretien_by_slot_token(
    session: Session,
    raw_token: str,
) -> CandidateSlotTokenContextRead:
    """Résout un lien email candidat (`/candidat/creneau/:token`) en lecture seule sans JWT."""
    cleaned = raw_token.strip()
    if len(cleaned) < 16:
        raise EntretienUnauthorizedError(
            "Jeton de sélection de créneau invalide.",
            code="SLOT_TOKEN_INVALID",
        )

    token_hash = _hash_slot_token(cleaned)
    token_row = session.exec(
        select(CandidateSlotToken).where(CandidateSlotToken.token_hash == token_hash)
    ).first()
    if token_row is None:
        raise EntretienUnauthorizedError(
            "Jeton de sélection de créneau invalide.",
            code="SLOT_TOKEN_INVALID",
        )
    if token_row.used_at is not None:
        raise EntretienUnauthorizedError(
            "Ce lien de sélection de créneau a déjà été utilisé.",
            code="SLOT_TOKEN_ALREADY_USED",
        )
    if token_row.expires_at <= utcnow():
        raise EntretienUnauthorizedError(
            "Ce lien de sélection de créneau a expiré.",
            code="SLOT_TOKEN_EXPIRED",
        )

    entretien = session.get(Entretien, token_row.entretien_id)
    if entretien is None:
        raise EntretienNotFoundError(
            f"Entretien {token_row.entretien_id} introuvable.",
            code="INTERVIEW_NOT_FOUND",
        )

    ctx = _require_candidature_context(session, entretien.candidature_id)
    offre_titre: str | None = None
    target_offre_id = entretien.offre_id if entretien.offre_id is not None else ctx.offre_id
    if target_offre_id is not None:
        offre_info = get_offre_notification_info(session, target_offre_id)
        if offre_info is not None:
            offre_titre = offre_info.titre

    hydrated = _hydrate_entretiens(
        session,
        [entretien],
        hide_internal_questions=True,
    )[0]
    return CandidateSlotTokenContextRead(
        entretien=hydrated,
        offre_titre=offre_titre,
        candidat_prenom=ctx.candidat_prenom,
        token_expires_at=token_row.expires_at,
    )


def update_entretien_preparation(
    session: Session,
    current_user: AuthenticatedUser,
    entretien_id: int,
    payload: EntretienPreparationUpdate,
) -> EntretienRead:
    """Met à jour les questions d'entretien (A7/A9) et/ou les consignes candidat."""
    entretien = session.get(Entretien, entretien_id)
    if entretien is None:
        raise EntretienNotFoundError(
            f"Entretien {entretien_id} introuvable.",
            code="INTERVIEW_NOT_FOUND",
        )

    if entretien.statut == StatutEntretien.ANNULE.value:
        raise EntretienConflictError(
            "Impossible de modifier la préparation d'un entretien annulé.",
            code="INTERVIEW_CANCELLED",
        )

    assignments = list(
        session.exec(
            select(EvaluationAssignment).where(
                EvaluationAssignment.entretien_id == entretien_id,
                col(EvaluationAssignment.status) != EvaluationAssignmentStatus.REVOQUEE.value,
            )
        ).all()
    )
    by_evaluator = {item.evaluator_id: item for item in assignments}

    if current_user.role in INTERVIEW_MANAGER_ROLES:
        pass
    elif current_user.role == UserRole.EVALUATEUR:
        if current_user.id not in by_evaluator:
            raise EntretienForbiddenError(
                "Accès interdit : vous n'êtes pas assigné activement à cet entretien.",
                code="INTERVIEW_NOT_ASSIGNED",
            )
        if payload.consignes_candidat is not None:
            raise EntretienForbiddenError(
                "Seul l'évaluateur interne peut modifier les consignes candidat.",
                code="CONSIGNES_FORBIDDEN",
            )
        if any(item.evaluator_id != current_user.id for item in payload.evaluations):
            raise EntretienForbiddenError(
                "Un évaluateur ne peut modifier que ses propres questions de préparation.",
                code="EVALUATOR_PREPARATION_FORBIDDEN",
            )
    else:
        raise EntretienForbiddenError()

    for eval_prep in payload.evaluations:
        if eval_prep.evaluator_id not in by_evaluator:
            raise EntretienValidationError(
                f"L'évaluateur {eval_prep.evaluator_id} n'est pas assigné à cet entretien.",
                code="EVALUATOR_NOT_ASSIGNED",
                field="evaluations",
            )

    demande_id = None
    if entretien.offre_id is not None:
        demande_id, _ = get_offre_audit_context(session, entretien.offre_id)

    try:
        updated_evaluators: list[int] = []
        for eval_prep in payload.evaluations:
            assignment = by_evaluator[eval_prep.evaluator_id]
            assignment.questions_json = list(eval_prep.questions_json)
            session.add(assignment)
            updated_evaluators.append(eval_prep.evaluator_id)

        if payload.consignes_candidat is not None:
            cleaned_consignes = payload.consignes_candidat.strip()
            entretien.consignes_candidat = cleaned_consignes or None
            session.add(entretien)

        record_audit_event(
            session,
            action="entretien.preparation_mise_a_jour",
            entity_type="entretien",
            entity_id=entretien_id,
            actor=_audit_actor(current_user),
            old_status=entretien.statut,
            new_status=entretien.statut,
            demande_id=demande_id,
            offre_id=entretien.offre_id,
            via_ia=payload.via_ia,
            metadata={
                "updated_evaluator_ids": updated_evaluators,
                "consignes_updated": payload.consignes_candidat is not None,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    refreshed = _require_persisted_entretien(session, entretien_id)
    return _hydrate_entretiens(session, [refreshed])[0]


# ---------------------------------------------------------------------------
# 3. Option B verrouillée côté Candidat (`POST /api/entretiens/{id}/candidat-reponse`)
# ---------------------------------------------------------------------------


def respond_as_candidat(
    session: Session,
    entretien_id: int,
    payload: CandidateResponseRequest,
    *,
    current_user: AuthenticatedUser | None = None,
    notification_port: NotificationPort | None = None,
) -> EntretienRead:
    """Traite la réponse Option B d'un candidat (JWT candidat OU jeton email SHA-256).

    Règles strictes (RG-21) :
    - `CONFIRMER` : confirme le créneau principal actif (`CONFIRME`).
    - `CHOISIR_PLAGE` : accepte UNIQUEMENT un `proposed_slot_id` existant et `PROPOSE`
      rattaché à cet entretien (annule l'ancien créneau, notifie, passe en `CONFIRME`).
    - `AUCUNE_PLAGE` : passe l'entretien ET la candidature en `REPORT_A_TRAITER` et alerte
      l'évaluateur interne.
    """
    notifier = notification_port or get_notification_port()

    if current_user is None and payload.token is None:
        raise EntretienUnauthorizedError(
            "Authentification requise : fournissez un JWT candidat ou un jeton email valide.",
            code="CANDIDATE_AUTH_REQUIRED",
        )

    entretien = session.get(Entretien, entretien_id)
    if entretien is None:
        raise EntretienNotFoundError(
            f"Entretien {entretien_id} introuvable.",
            code="INTERVIEW_NOT_FOUND",
        )

    ctx = _require_candidature_context(session, entretien.candidature_id)

    token_row: CandidateSlotToken | None = None
    actor_user_id: int
    actor_email: str | None = ctx.candidat_email

    if current_user is not None:
        if current_user.role != UserRole.CANDIDAT:
            raise EntretienForbiddenError(
                "Seul le candidat concerné peut répondre à une proposition de créneau.",
                code="ROLE_FORBIDDEN",
            )
        if ctx.candidat_user_id != current_user.id:
            raise EntretienForbiddenError(
                "Accès interdit : cet entretien ne vous appartient pas.",
                code="CANDIDATE_NOT_OWNER",
            )
        actor_user_id = current_user.id
        actor_email = current_user.email

    if payload.token is not None:
        token_hash = _hash_slot_token(payload.token)
        token_row = session.exec(
            select(CandidateSlotToken)
            .where(CandidateSlotToken.token_hash == token_hash)
            .with_for_update()
        ).first()
        if (
            token_row is None
            or token_row.entretien_id != entretien_id
            or token_row.candidat_id != ctx.candidat_id
        ):
            raise EntretienUnauthorizedError(
                "Jeton de sélection de créneau invalide.",
                code="SLOT_TOKEN_INVALID",
            )
        if token_row.used_at is not None:
            raise EntretienUnauthorizedError(
                "Ce lien de sélection de créneau a déjà été utilisé.",
                code="SLOT_TOKEN_ALREADY_USED",
            )
        if token_row.expires_at <= utcnow():
            raise EntretienUnauthorizedError(
                "Ce lien de sélection de créneau a expiré.",
                code="SLOT_TOKEN_EXPIRED",
            )
        if current_user is None:
            actor_user_id = (
                ctx.candidat_user_id if ctx.candidat_user_id is not None else ctx.candidat_id
            )

    if entretien.statut in (StatutEntretien.ANNULE.value, StatutEntretien.REALISE.value):
        raise EntretienConflictError(
            f"Impossible de répondre sur un entretien en statut {entretien.statut}.",
            code="INTERVIEW_NOT_RESPONDABLE",
        )

    active_assignments = list(
        session.exec(
            select(EvaluationAssignment).where(
                EvaluationAssignment.entretien_id == entretien_id,
                col(EvaluationAssignment.status).in_([s.value for s in ACTIVE_ASSIGNMENT_STATUSES]),
            )
        ).all()
    )
    evaluator_ids = [a.evaluator_id for a in active_assignments]

    demande_id = None
    if entretien.offre_id is not None:
        demande_id, _ = get_offre_audit_context(session, entretien.offre_id)

    old_statut = entretien.statut
    old_debut = entretien.debut
    old_fin = entretien.fin
    audit_actor = AuditActor(user_id=actor_user_id, role=UserRole.CANDIDAT.value, email=actor_email)
    event_to_send: InterviewNotificationEvent

    try:
        all_slots = list(
            session.exec(
                select(ProposedSlot).where(ProposedSlot.entretien_id == entretien_id)
            ).all()
        )
        active_proposed_slots = [
            s for s in all_slots if s.statut == StatutProposedSlot.PROPOSE.value
        ]

        if payload.action == CandidateResponseAction.CONFIRMER:
            primary_slot = next((s for s in active_proposed_slots if s.is_primary), None)
            if primary_slot is None:
                raise EntretienValidationError(
                    "Aucun créneau principal actif à confirmer sur cet entretien.",
                    code="NO_ACTIVE_PRIMARY_SLOT",
                    field="action",
                )
            if payload.proposed_slot_id is not None and payload.proposed_slot_id != primary_slot.id:
                raise EntretienValidationError(
                    "Pour choisir une autre plage que le créneau principal, "
                    "utilisez CHOISIR_PLAGE.",
                    code="INVALID_PRIMARY_SLOT",
                    field="proposed_slot_id",
                )

            _lock_evaluators(session, evaluator_ids)
            _assert_no_evaluator_conflict(
                session,
                evaluator_ids=evaluator_ids,
                debut=primary_slot.debut,
                fin=primary_slot.fin,
                exclude_entretien_id=entretien_id,
            )

            primary_slot.statut = StatutProposedSlot.ACCEPTE.value
            session.add(primary_slot)
            for other in active_proposed_slots:
                if other.id != primary_slot.id:
                    other.statut = StatutProposedSlot.REFUSE.value
                    session.add(other)

            entretien.debut = primary_slot.debut
            entretien.fin = primary_slot.fin
            entretien.statut = StatutEntretien.CONFIRME.value
            session.add(entretien)

            sync_candidature_status_from_entretien(
                session,
                candidature_id=entretien.candidature_id,
                target_status=StatutCandidature.ENTRETIEN_PLANIFIE,
                actor_id=ctx.candidat_user_id,
                commentaire=f"Créneau principal confirmé pour l'entretien #{entretien_id}.",
            )

            record_audit_event(
                session,
                action="entretien.candidat_confirme",
                entity_type="entretien",
                entity_id=entretien_id,
                actor=audit_actor,
                old_status=old_statut,
                new_status=StatutEntretien.CONFIRME.value,
                demande_id=demande_id,
                offre_id=entretien.offre_id,
                metadata={
                    "proposed_slot_id": primary_slot.id,
                    "debut": primary_slot.debut.isoformat(),
                    "fin": primary_slot.fin.isoformat(),
                    "auth_mode": "token" if token_row is not None else "jwt",
                },
            )
            event_to_send = InterviewNotificationEvent(
                event_type="entretien.confirmation",
                entretien_id=entretien_id,
                candidature_id=entretien.candidature_id,
                offre_id=entretien.offre_id,
                candidat_email=ctx.candidat_email,
                evaluator_ids=tuple(evaluator_ids),
                organise_par=entretien.organise_par,
                new_debut=primary_slot.debut,
                new_fin=primary_slot.fin,
            )

        elif payload.action == CandidateResponseAction.CHOISIR_PLAGE:
            chosen = next(
                (s for s in active_proposed_slots if s.id == payload.proposed_slot_id),
                None,
            )
            if chosen is None:
                raise EntretienValidationError(
                    "Option B : la plage demandée n'existe pas ou n'est plus proposée "
                    "pour cet entretien.",
                    code="INVALID_PROPOSED_SLOT",
                    field="proposed_slot_id",
                )

            _lock_evaluators(session, evaluator_ids)
            _assert_no_evaluator_conflict(
                session,
                evaluator_ids=evaluator_ids,
                debut=chosen.debut,
                fin=chosen.fin,
                exclude_entretien_id=entretien_id,
            )

            for other in active_proposed_slots:
                if other.id == chosen.id:
                    other.statut = StatutProposedSlot.ACCEPTE.value
                    other.is_primary = True
                else:
                    other.statut = StatutProposedSlot.REFUSE.value
                    other.is_primary = False
                session.add(other)

            entretien.debut = chosen.debut
            entretien.fin = chosen.fin
            entretien.statut = StatutEntretien.CONFIRME.value
            session.add(entretien)

            sync_candidature_status_from_entretien(
                session,
                candidature_id=entretien.candidature_id,
                target_status=StatutCandidature.ENTRETIEN_PLANIFIE,
                actor_id=ctx.candidat_user_id,
                commentaire=(
                    f"Plage #{chosen.id} choisie par le candidat pour l'entretien #{entretien_id}."
                ),
            )

            record_audit_event(
                session,
                action="entretien.candidat_choisit_plage",
                entity_type="entretien",
                entity_id=entretien_id,
                actor=audit_actor,
                old_status=old_statut,
                new_status=StatutEntretien.CONFIRME.value,
                demande_id=demande_id,
                offre_id=entretien.offre_id,
                metadata={
                    "chosen_slot_id": chosen.id,
                    "old_debut": old_debut.isoformat(),
                    "old_fin": old_fin.isoformat(),
                    "new_debut": chosen.debut.isoformat(),
                    "new_fin": chosen.fin.isoformat(),
                    "auth_mode": "token" if token_row is not None else "jwt",
                },
            )
            event_to_send = InterviewNotificationEvent(
                event_type="entretien.changement_plage",
                entretien_id=entretien_id,
                candidature_id=entretien.candidature_id,
                offre_id=entretien.offre_id,
                candidat_email=ctx.candidat_email,
                evaluator_ids=tuple(evaluator_ids),
                organise_par=entretien.organise_par,
                old_debut=old_debut,
                old_fin=old_fin,
                new_debut=chosen.debut,
                new_fin=chosen.fin,
            )

        else:
            # AUCUNE_PLAGE -> REPORT_A_TRAITER sur l'entretien ET sur la candidature (cas Sarah).
            for slot in active_proposed_slots:
                slot.statut = StatutProposedSlot.REFUSE.value
                slot.is_primary = False
                session.add(slot)

            entretien.statut = StatutEntretien.REPORT_A_TRAITER.value
            if payload.commentaire is not None:
                entretien.commentaire_candidat = payload.commentaire
            session.add(entretien)

            sync_candidature_status_from_entretien(
                session,
                candidature_id=entretien.candidature_id,
                target_status=StatutCandidature.REPORT_A_TRAITER,
                actor_id=ctx.candidat_user_id,
                commentaire=payload.commentaire or "Aucune plage proposée ne convient au candidat.",
            )

            record_audit_event(
                session,
                action="entretien.candidat_report_demande",
                entity_type="entretien",
                entity_id=entretien_id,
                actor=audit_actor,
                old_status=old_statut,
                new_status=StatutEntretien.REPORT_A_TRAITER.value,
                motif=payload.commentaire,
                demande_id=demande_id,
                offre_id=entretien.offre_id,
                metadata={
                    "refused_slot_ids": [s.id for s in active_proposed_slots],
                    "auth_mode": "token" if token_row is not None else "jwt",
                },
            )
            event_to_send = InterviewNotificationEvent(
                event_type="entretien.report_a_traiter",
                entretien_id=entretien_id,
                candidature_id=entretien.candidature_id,
                offre_id=entretien.offre_id,
                candidat_email=ctx.candidat_email,
                evaluator_ids=tuple(evaluator_ids),
                organise_par=entretien.organise_par,
                old_debut=old_debut,
                old_fin=old_fin,
                motif=payload.commentaire,
            )

        if token_row is not None:
            token_row.used_at = utcnow()
            session.add(token_row)

        session.commit()
    except Exception:
        session.rollback()
        raise

    notifier.send(event_to_send)

    refreshed = _require_persisted_entretien(session, entretien_id)
    return _hydrate_entretiens(session, [refreshed], hide_internal_questions=True)[0]


# ---------------------------------------------------------------------------
# 4. Reprogrammation atomique, annulation & désistement d'urgence (RG-22)
# ---------------------------------------------------------------------------


def reprogrammer_entretien(
    session: Session,
    current_user: AuthenticatedUser,
    entretien_id: int,
    payload: ReprogrammerEntretienRequest,
    *,
    notification_port: NotificationPort | None = None,
) -> EntretienWithTokenRead:
    """Reprogramme atomiquement un entretien : annule l'ancien créneau, révoque les
    évaluateurs remplacés (ABAC), génère de nouvelles plages Option B et notifie."""
    if current_user.role not in INTERVIEW_MANAGER_ROLES:
        raise EntretienForbiddenError(
            "Seul l'évaluateur interne (ou un administrateur) peut reprogrammer un entretien.",
            code="ROLE_FORBIDDEN",
        )

    entretien = session.get(Entretien, entretien_id)
    if entretien is None:
        raise EntretienNotFoundError(
            f"Entretien {entretien_id} introuvable.",
            code="INTERVIEW_NOT_FOUND",
        )

    if entretien.statut in (StatutEntretien.ANNULE.value, StatutEntretien.REALISE.value):
        raise EntretienConflictError(
            f"Impossible de reprogrammer un entretien en statut {entretien.statut}.",
            code="INTERVIEW_NOT_RESCHEDULABLE",
        )

    ctx = _require_candidature_context(session, entretien.candidature_id)
    notifier = notification_port or get_notification_port()

    existing_assignments = list(
        session.exec(
            select(EvaluationAssignment).where(
                EvaluationAssignment.entretien_id == entretien_id,
                col(EvaluationAssignment.status) != EvaluationAssignmentStatus.REVOQUEE.value,
            )
        ).all()
    )

    if payload.assignments is not None:
        _validate_evaluators_and_competences(session, payload.assignments)
        target_evaluator_ids = [item.evaluator_id for item in payload.assignments]
    else:
        target_evaluator_ids = [item.evaluator_id for item in existing_assignments]
        if not target_evaluator_ids:
            raise EntretienValidationError(
                "Aucun évaluateur actif n'est affecté : fournissez `assignments` "
                "pour reprogrammer.",
                code="EVALUATOR_REQUIRED_FOR_RESCHEDULE",
                field="assignments",
            )

    duree_minutes = (
        payload.duree_minutes
        if payload.duree_minutes is not None
        else max(15, int((payload.fin - payload.debut).total_seconds() // 60))
    )
    if duree_minutes > 480:
        raise EntretienValidationError(
            "La durée d'un entretien ne peut pas dépasser 480 minutes.",
            code="INVALID_DURATION",
            field="duree_minutes",
        )

    old_statut = entretien.statut
    old_debut = entretien.debut
    old_fin = entretien.fin
    demande_id = None
    if entretien.offre_id is not None:
        demande_id, _ = get_offre_audit_context(session, entretien.offre_id)

    lock_ids = sorted(set(target_evaluator_ids) | {a.evaluator_id for a in existing_assignments})

    try:
        _lock_evaluators(session, lock_ids)
        _assert_no_evaluator_conflict(
            session,
            evaluator_ids=target_evaluator_ids,
            debut=payload.debut,
            fin=payload.fin,
            exclude_entretien_id=entretien_id,
        )

        new_slots = _prepare_proposed_slots(
            session,
            evaluator_ids=target_evaluator_ids,
            duree_minutes=duree_minutes,
            primary_debut=payload.debut,
            primary_fin=payload.fin,
            explicit_slots=payload.proposed_slots,
            auto_generate_slots=payload.auto_generate_slots,
            exclude_entretien_id=entretien_id,
        )

        # Expire toutes les anciennes plages proposées/acceptées et les anciens tokens.
        old_slots = session.exec(
            select(ProposedSlot).where(ProposedSlot.entretien_id == entretien_id)
        ).all()
        for slot in old_slots:
            if slot.statut in (
                StatutProposedSlot.PROPOSE.value,
                StatutProposedSlot.ACCEPTE.value,
            ):
                slot.statut = StatutProposedSlot.EXPIRE.value
            slot.is_primary = False
            session.add(slot)
        session.flush()

        _invalidate_active_slot_tokens(session, entretien_id)

        for slot_debut, slot_fin, is_primary in new_slots:
            session.add(
                ProposedSlot(
                    entretien_id=entretien_id,
                    debut=slot_debut,
                    fin=slot_fin,
                    statut=StatutProposedSlot.PROPOSE.value,
                    is_primary=is_primary,
                )
            )

        revoked_evaluator_ids: list[int] = []
        added_evaluator_ids: list[int] = []
        if payload.assignments is not None:
            existing_by_eval = {a.evaluator_id: a for a in existing_assignments}
            desired_by_eval = {a.evaluator_id: a for a in payload.assignments}

            # Révocation immédiate des évaluateurs remplacés (anti-faille Mehdi ABAC).
            for eval_id, old_assign in existing_by_eval.items():
                if eval_id not in desired_by_eval:
                    old_assign.status = EvaluationAssignmentStatus.REVOQUEE.value
                    session.add(old_assign)
                    revoked_evaluator_ids.append(eval_id)
                else:
                    desired = desired_by_eval[eval_id]
                    old_assign.critere_ids = list(desired.critere_ids)
                    if desired.questions_json:
                        old_assign.questions_json = list(desired.questions_json)
                    old_assign.status = EvaluationAssignmentStatus.ASSIGNEE.value
                    session.add(old_assign)

            for eval_id, desired in desired_by_eval.items():
                if eval_id not in existing_by_eval:
                    session.add(
                        EvaluationAssignment(
                            entretien_id=entretien_id,
                            evaluator_id=eval_id,
                            critere_ids=list(desired.critere_ids),
                            questions_json=list(desired.questions_json),
                            status=EvaluationAssignmentStatus.ASSIGNEE.value,
                        )
                    )
                    added_evaluator_ids.append(eval_id)

        entretien.debut = payload.debut
        entretien.fin = payload.fin
        entretien.duree_minutes = duree_minutes
        if payload.modalite is not None:
            entretien.modalite = payload.modalite.value
        if payload.lieu_ou_lien is not None:
            entretien.lieu_ou_lien = payload.lieu_ou_lien
        if payload.consignes_candidat is not None:
            cleaned = payload.consignes_candidat.strip()
            entretien.consignes_candidat = cleaned or None
        entretien.statut = StatutEntretien.REPROGRAMME.value
        session.add(entretien)

        raw_token, token_expires_at = _issue_candidate_slot_token(
            session,
            entretien_id=entretien_id,
            candidat_id=ctx.candidat_id,
            ttl_hours=payload.token_ttl_hours,
        )

        sync_candidature_status_from_entretien(
            session,
            candidature_id=entretien.candidature_id,
            target_status=StatutCandidature.REPROGRAMME,
            actor_id=current_user.id,
            commentaire=payload.motif,
            via_ia=payload.via_ia,
        )

        record_audit_event(
            session,
            action="entretien.reprogramme",
            entity_type="entretien",
            entity_id=entretien_id,
            actor=_audit_actor(current_user),
            old_status=old_statut,
            new_status=StatutEntretien.REPROGRAMME.value,
            motif=payload.motif,
            demande_id=demande_id,
            offre_id=entretien.offre_id,
            via_ia=payload.via_ia,
            metadata={
                "old_debut": old_debut.isoformat(),
                "old_fin": old_fin.isoformat(),
                "new_debut": payload.debut.isoformat(),
                "new_fin": payload.fin.isoformat(),
                "evaluator_ids": target_evaluator_ids,
                "revoked_evaluator_ids": revoked_evaluator_ids,
                "added_evaluator_ids": added_evaluator_ids,
                "proposed_slots_count": len(new_slots),
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    all_notified_evaluators = tuple(sorted(set(target_evaluator_ids) | set(revoked_evaluator_ids)))
    notifier.send(
        InterviewNotificationEvent(
            event_type="entretien.reprogrammation",
            entretien_id=entretien_id,
            candidature_id=entretien.candidature_id,
            offre_id=entretien.offre_id,
            candidat_email=ctx.candidat_email,
            evaluator_ids=all_notified_evaluators,
            organise_par=entretien.organise_par,
            old_debut=old_debut,
            old_fin=old_fin,
            new_debut=payload.debut,
            new_fin=payload.fin,
            motif=payload.motif,
            candidate_token=raw_token,
        )
    )

    refreshed = _require_persisted_entretien(session, entretien_id)
    detail = _hydrate_entretiens(session, [refreshed])[0]
    return EntretienWithTokenRead(
        **detail.model_dump(),
        candidate_slot_token=raw_token,
        candidate_slot_token_expires_at=token_expires_at,
    )


def annuler_entretien(
    session: Session,
    current_user: AuthenticatedUser,
    entretien_id: int,
    payload: AnnulerEntretienRequest,
    *,
    notification_port: NotificationPort | None = None,
) -> EntretienRead:
    """Annule un entretien avec motif obligatoire, révoque les accès évaluateurs et notifie."""
    if current_user.role not in INTERVIEW_MANAGER_ROLES:
        raise EntretienForbiddenError(
            "Seul l'évaluateur interne (ou un administrateur) peut annuler un entretien.",
            code="ROLE_FORBIDDEN",
        )

    entretien = session.get(Entretien, entretien_id)
    if entretien is None:
        raise EntretienNotFoundError(
            f"Entretien {entretien_id} introuvable.",
            code="INTERVIEW_NOT_FOUND",
        )
    if entretien.statut in (StatutEntretien.ANNULE.value, StatutEntretien.REALISE.value):
        raise EntretienConflictError(
            f"Impossible d'annuler un entretien en statut {entretien.statut}.",
            code="INTERVIEW_NOT_CANCELLABLE",
        )

    ctx = _require_candidature_context(session, entretien.candidature_id)
    notifier = notification_port or get_notification_port()
    old_statut = entretien.statut
    demande_id = None
    if entretien.offre_id is not None:
        demande_id, _ = get_offre_audit_context(session, entretien.offre_id)

    try:
        assignments = session.exec(
            select(EvaluationAssignment).where(
                EvaluationAssignment.entretien_id == entretien_id,
                col(EvaluationAssignment.status) != EvaluationAssignmentStatus.REVOQUEE.value,
            )
        ).all()
        revoked_ids: list[int] = []
        for assignment in assignments:
            assignment.status = EvaluationAssignmentStatus.REVOQUEE.value
            session.add(assignment)
            revoked_ids.append(assignment.evaluator_id)

        slots = session.exec(
            select(ProposedSlot).where(ProposedSlot.entretien_id == entretien_id)
        ).all()
        for slot in slots:
            if slot.statut in (
                StatutProposedSlot.PROPOSE.value,
                StatutProposedSlot.ACCEPTE.value,
            ):
                slot.statut = StatutProposedSlot.EXPIRE.value
            slot.is_primary = False
            session.add(slot)

        _invalidate_active_slot_tokens(session, entretien_id)

        entretien.statut = StatutEntretien.ANNULE.value
        session.add(entretien)

        record_audit_event(
            session,
            action="entretien.annule",
            entity_type="entretien",
            entity_id=entretien_id,
            actor=_audit_actor(current_user),
            old_status=old_statut,
            new_status=StatutEntretien.ANNULE.value,
            motif=payload.motif,
            demande_id=demande_id,
            offre_id=entretien.offre_id,
            via_ia=payload.via_ia,
            metadata={"revoked_evaluator_ids": revoked_ids},
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    notifier.send(
        InterviewNotificationEvent(
            event_type="entretien.annulation",
            entretien_id=entretien_id,
            candidature_id=entretien.candidature_id,
            offre_id=entretien.offre_id,
            candidat_email=ctx.candidat_email,
            evaluator_ids=tuple(revoked_ids),
            organise_par=entretien.organise_par,
            old_debut=entretien.debut,
            old_fin=entretien.fin,
            motif=payload.motif,
        )
    )

    refreshed = _require_persisted_entretien(session, entretien_id)
    return _hydrate_entretiens(session, [refreshed])[0]


def _apply_unavailability_block(
    session: Session,
    *,
    evaluator_id: int,
    debut: datetime,
    fin: datetime,
) -> AvailabilitySlot:
    """Découpe proprement les disponibilités chevauchantes et enregistre le bloc indisponible."""
    overlapping = list(
        session.exec(
            select(AvailabilitySlot)
            .where(
                AvailabilitySlot.user_id == evaluator_id,
                col(AvailabilitySlot.debut) < fin,
                col(AvailabilitySlot.fin) > debut,
            )
            .order_by(col(AvailabilitySlot.debut).asc())
        ).all()
    )

    merged_debut = debut
    merged_fin = fin
    fragments_to_create: list[tuple[datetime, datetime]] = []

    for slot in overlapping:
        if slot.disponible:
            if slot.debut < debut:
                fragments_to_create.append((slot.debut, debut))
            if slot.fin > fin:
                fragments_to_create.append((fin, slot.fin))
            session.delete(slot)
        else:
            # Fusionne les blocs d'indisponibilité chevauchants (respecte l'EXCLUDE gist).
            merged_debut = min(merged_debut, slot.debut)
            merged_fin = max(merged_fin, slot.fin)
            session.delete(slot)

    # Flush des suppressions avant réinsertion pour satisfaire la contrainte EXCLUDE gist.
    session.flush()

    for frag_debut, frag_fin in fragments_to_create:
        if frag_fin > frag_debut:
            session.add(
                AvailabilitySlot(
                    user_id=evaluator_id,
                    debut=frag_debut,
                    fin=frag_fin,
                    disponible=True,
                )
            )

    unavail_slot = AvailabilitySlot(
        user_id=evaluator_id,
        debut=merged_debut,
        fin=merged_fin,
        disponible=False,
    )
    session.add(unavail_slot)
    session.flush()
    return unavail_slot


def declarer_desistement(
    session: Session,
    current_user: AuthenticatedUser,
    payload: DesistementRequest,
    *,
    notification_port: NotificationPort | None = None,
) -> DesistementResponse:
    """Désistement d'urgence d'un évaluateur (cas Mehdi, RG-22).

    - Marque la plage en indisponibilité (découpe propre des disponibilités existantes).
    - Identifie tous les entretiens impactés sur la plage (ex. les 5 entretiens de Mehdi).
    - Passe chaque entretien impacté et sa candidature en `REPORT_A_TRAITER`, révoque
      l'affectation de l'évaluateur désisté, journalise dans `audit_logs` et notifie.
    """
    if current_user.role == UserRole.EVALUATEUR:
        target_evaluator_id = current_user.id
        if payload.evaluator_id is not None and payload.evaluator_id != current_user.id:
            raise EntretienForbiddenError(
                "Un évaluateur ne peut déclarer un désistement que pour lui-même.",
                code="DESISTEMENT_OTHER_USER_FORBIDDEN",
            )
    elif current_user.role in INTERVIEW_MANAGER_ROLES:
        target_evaluator_id = (
            payload.evaluator_id if payload.evaluator_id is not None else current_user.id
        )
        if target_evaluator_id != current_user.id:
            users = list_active_users_by_ids(
                session,
                [target_evaluator_id],
                roles=list(EVALUATOR_ROLES),
            )
            if not users:
                raise EntretienValidationError(
                    f"Évaluateur {target_evaluator_id} introuvable ou inactif.",
                    code="INVALID_EVALUATOR",
                    field="evaluator_id",
                )
    else:
        raise EntretienForbiddenError(
            "Votre rôle ne permet pas de déclarer un désistement d'évaluateur.",
            code="ROLE_FORBIDDEN",
        )

    notifier = notification_port or get_notification_port()
    notifications_to_send: list[InterviewNotificationEvent] = []
    impacted_items: list[ImpactedEntretienRead] = []

    try:
        _lock_evaluators(session, [target_evaluator_id])

        unavail_slot = _apply_unavailability_block(
            session,
            evaluator_id=target_evaluator_id,
            debut=payload.debut,
            fin=payload.fin,
        )
        unavail_slot_id = _require_id(unavail_slot.id, "availability_slot")

        active_status_values = [item.value for item in ACTIVE_ASSIGNMENT_STATUSES]
        impacted_rows = session.exec(
            select(Entretien, EvaluationAssignment)
            .join(EvaluationAssignment, col(EvaluationAssignment.entretien_id) == col(Entretien.id))
            .where(
                EvaluationAssignment.evaluator_id == target_evaluator_id,
                col(EvaluationAssignment.status).in_(active_status_values),
                col(Entretien.statut).notin_(
                    [StatutEntretien.ANNULE.value, StatutEntretien.REALISE.value]
                ),
                col(Entretien.debut) < payload.fin,
                col(Entretien.fin) > payload.debut,
            )
            .order_by(col(Entretien.debut).asc(), col(Entretien.id).asc())
        ).all()

        for entretien, assignment in impacted_rows:
            eid = _require_id(entretien.id, "entretien")
            old_statut = StatutEntretien(entretien.statut)
            entretien.statut = StatutEntretien.REPORT_A_TRAITER.value
            assignment.status = EvaluationAssignmentStatus.REVOQUEE.value
            session.add(entretien)
            session.add(assignment)

            sync_candidature_status_from_entretien(
                session,
                candidature_id=entretien.candidature_id,
                target_status=StatutCandidature.REPORT_A_TRAITER,
                actor_id=current_user.id,
                commentaire=f"Désistement évaluateur #{target_evaluator_id} : {payload.motif}",
                via_ia=payload.via_ia,
            )

            demande_id = None
            if entretien.offre_id is not None:
                demande_id, _ = get_offre_audit_context(session, entretien.offre_id)

            record_audit_event(
                session,
                action="entretien.desistement_evaluateur",
                entity_type="entretien",
                entity_id=eid,
                actor=_audit_actor(current_user),
                old_status=old_statut.value,
                new_status=StatutEntretien.REPORT_A_TRAITER.value,
                motif=payload.motif,
                demande_id=demande_id,
                offre_id=entretien.offre_id,
                via_ia=payload.via_ia,
                metadata={
                    "evaluator_id": target_evaluator_id,
                    "unavailability_slot_id": unavail_slot_id,
                    "debut": payload.debut.isoformat(),
                    "fin": payload.fin.isoformat(),
                    "critere_ids": list(assignment.critere_ids),
                },
            )

            ctx = get_candidature_interview_context(session, entretien.candidature_id)
            notifications_to_send.append(
                InterviewNotificationEvent(
                    event_type="entretien.desistement_urgence",
                    entretien_id=eid,
                    candidature_id=entretien.candidature_id,
                    offre_id=entretien.offre_id,
                    candidat_email=ctx.candidat_email if ctx is not None else None,
                    evaluator_ids=(target_evaluator_id,),
                    organise_par=entretien.organise_par,
                    old_debut=entretien.debut,
                    old_fin=entretien.fin,
                    motif=payload.motif,
                )
            )

            impacted_items.append(
                ImpactedEntretienRead(
                    entretien_id=eid,
                    candidature_id=entretien.candidature_id,
                    offre_id=entretien.offre_id,
                    debut=entretien.debut,
                    fin=entretien.fin,
                    old_statut=old_statut,
                    new_statut=StatutEntretien.REPORT_A_TRAITER,
                    critere_ids=list(assignment.critere_ids),
                    organise_par=entretien.organise_par,
                )
            )

        if not impacted_items:
            record_audit_event(
                session,
                action="entretien.desistement_evaluateur",
                entity_type="availability_slot",
                entity_id=unavail_slot_id,
                actor=_audit_actor(current_user),
                new_status="INDISPONIBLE",
                motif=payload.motif,
                via_ia=payload.via_ia,
                metadata={
                    "evaluator_id": target_evaluator_id,
                    "debut": payload.debut.isoformat(),
                    "fin": payload.fin.isoformat(),
                    "impacted_count": 0,
                },
            )

        session.commit()
    except Exception:
        session.rollback()
        raise

    for event in notifications_to_send:
        notifier.send(event)

    return DesistementResponse(
        evaluator_id=target_evaluator_id,
        debut=payload.debut,
        fin=payload.fin,
        motif=payload.motif,
        unavailability_slot_id=unavail_slot_id,
        impacted_count=len(impacted_items),
        impacted_entretiens=impacted_items,
    )


# ---------------------------------------------------------------------------
# 5. Contraintes candidat (`GET /api/candidatures/{id}/contraintes` — Agent A7)
# ---------------------------------------------------------------------------


def get_candidature_contraintes(
    session: Session,
    current_user: AuthenticatedUser,
    candidature_id: int,
) -> CandidatureContraintesRead:
    """Agrège les contraintes, plages refusées/acceptées et commentaires d'un candidat (A7)."""
    ctx = _require_candidature_context(session, candidature_id)

    if current_user.role in CONTRAINTES_INTERNAL_ROLES:
        pass
    elif current_user.role == UserRole.CANDIDAT:
        if ctx.candidat_user_id != current_user.id:
            raise EntretienForbiddenError(
                "Accès interdit : cette candidature ne vous appartient pas.",
                code="CANDIDATURE_OUT_OF_SCOPE",
            )
    else:
        raise EntretienForbiddenError(
            "Votre rôle ne permet pas de consulter les contraintes de planification.",
            code="ROLE_FORBIDDEN",
        )

    entretiens = list(
        session.exec(
            select(Entretien)
            .where(Entretien.candidature_id == candidature_id)
            .order_by(col(Entretien.debut).asc(), col(Entretien.id).asc())
        ).all()
    )
    entretien_ids = [_require_id(item.id, "entretien") for item in entretiens]

    slots: list[ProposedSlot] = []
    if entretien_ids:
        slots = list(
            session.exec(
                select(ProposedSlot)
                .where(col(ProposedSlot.entretien_id).in_(entretien_ids))
                .order_by(col(ProposedSlot.debut).asc(), col(ProposedSlot.id).asc())
            ).all()
        )

    plages_acceptees: list[ContrainteSlotSummary] = []
    plages_refusees: list[ContrainteSlotSummary] = []
    for slot in slots:
        summary = ContrainteSlotSummary(
            entretien_id=slot.entretien_id,
            slot_id=_require_id(slot.id, "proposed_slot"),
            debut=slot.debut,
            fin=slot.fin,
            statut=StatutProposedSlot(slot.statut),
        )
        if slot.statut == StatutProposedSlot.ACCEPTE.value:
            plages_acceptees.append(summary)
        elif slot.statut in (StatutProposedSlot.REFUSE.value, StatutProposedSlot.EXPIRE.value):
            plages_refusees.append(summary)

    entretiens_existants = [
        ContrainteEntretienSummary(
            entretien_id=_require_id(item.id, "entretien"),
            type=TypeEntretien(item.type),
            debut=item.debut,
            fin=item.fin,
            statut=StatutEntretien(item.statut),
            commentaire_candidat=item.commentaire_candidat,
        )
        for item in entretiens
    ]
    commentaires = [
        item.commentaire_candidat
        for item in entretiens
        if item.commentaire_candidat is not None and item.commentaire_candidat.strip()
    ]
    has_pending_report = any(
        item.statut == StatutEntretien.REPORT_A_TRAITER.value for item in entretiens
    )

    return CandidatureContraintesRead(
        candidature_id=ctx.id,
        offre_id=ctx.offre_id,
        candidat_id=ctx.candidat_id,
        statut_candidature=ctx.statut.value,
        has_pending_report=has_pending_report,
        entretiens_existants=entretiens_existants,
        plages_acceptees=plages_acceptees,
        plages_refusees=plages_refusees,
        commentaires_candidat=commentaires,
    )


# ---------------------------------------------------------------------------
# 6. Helpers inter-modules pour `evaluations` & `notifications` (BE-09)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EntretienEvaluationContext:
    """Projection d'un entretien et de l'affectation d'un évaluateur pour `evaluations`."""

    entretien_id: int
    candidature_id: int
    offre_id: int | None
    offre_version_id: int
    entretien_statut: StatutEntretien
    assignment_id: int | None
    assignment_status: EvaluationAssignmentStatus | None
    assigned_critere_ids: tuple[int, ...]
    all_evaluator_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class EntretienSummaryForEvaluation:
    """Métadonnées minimales d'un entretien pour l'hydratation / filtrage des évaluations."""

    entretien_id: int
    candidature_id: int
    offre_id: int | None
    offre_version_id: int
    statut: StatutEntretien
    assigned_criteres_by_evaluator: dict[int, tuple[int, ...]]


@dataclass(frozen=True, slots=True)
class EntretienNotificationSlot:
    debut: datetime
    fin: datetime
    is_primary: bool


@dataclass(frozen=True, slots=True)
class EntretienNotificationDetails:
    """Détails complets d'un entretien pour le rendu des emails SMTP / Mailpit."""

    entretien_id: int
    candidature_id: int
    offre_id: int | None
    type: TypeEntretien
    duree_minutes: int
    modalite: ModaliteEntretien
    lieu_ou_lien: str
    debut: datetime
    fin: datetime
    statut: StatutEntretien
    consignes_candidat: str | None
    proposed_slots: tuple[EntretienNotificationSlot, ...]


def get_entretien_evaluation_context(
    session: Session,
    entretien_id: int,
    evaluator_id: int,
) -> EntretienEvaluationContext | None:
    """Retourne le contexte d'entretien et l'affectation d'un évaluateur (sans import ORM)."""
    entretien = session.get(Entretien, entretien_id)
    if entretien is None:
        return None

    assignments = list(
        session.exec(
            select(EvaluationAssignment)
            .where(EvaluationAssignment.entretien_id == entretien_id)
            .order_by(col(EvaluationAssignment.id).desc())
        ).all()
    )
    # Priorité à une affectation non révoquée s'il existe un historique révoqué + réassigné.
    matching = [a for a in assignments if a.evaluator_id == evaluator_id]
    selected: EvaluationAssignment | None = next(
        (a for a in matching if a.status != EvaluationAssignmentStatus.REVOQUEE.value),
        matching[0] if matching else None,
    )
    all_evaluator_ids = tuple(sorted({a.evaluator_id for a in assignments}))

    return EntretienEvaluationContext(
        entretien_id=_require_id(entretien.id, "entretien"),
        candidature_id=entretien.candidature_id,
        offre_id=entretien.offre_id,
        offre_version_id=entretien.offre_version_id,
        entretien_statut=StatutEntretien(entretien.statut),
        assignment_id=_require_id(selected.id, "evaluation_assignment") if selected else None,
        assignment_status=EvaluationAssignmentStatus(selected.status) if selected else None,
        assigned_critere_ids=tuple(int(c) for c in selected.critere_ids) if selected else (),
        all_evaluator_ids=all_evaluator_ids,
    )


def mark_assignment_in_progress(
    session: Session,
    *,
    entretien_id: int,
    evaluator_id: int,
) -> None:
    """Passe `evaluation_assignment.status` de `ASSIGNEE` à `EN_COURS` dans la transaction."""
    assignment = session.exec(
        select(EvaluationAssignment)
        .where(
            EvaluationAssignment.entretien_id == entretien_id,
            EvaluationAssignment.evaluator_id == evaluator_id,
            col(EvaluationAssignment.status) == EvaluationAssignmentStatus.ASSIGNEE.value,
        )
        .with_for_update()
    ).first()
    if assignment is not None:
        assignment.status = EvaluationAssignmentStatus.EN_COURS.value
        session.add(assignment)
        session.flush()


def mark_assignment_submitted(
    session: Session,
    *,
    entretien_id: int,
    evaluator_id: int,
) -> bool:
    """Passe `evaluation_assignment.status` à `SOUMISE` (révocation immédiate ABAC CV).

    Si toutes les affectations non révoquées de l'entretien sont désormais `SOUMISE`,
    marque l'entretien `REALISE` et synchronise la candidature en `EVALUEE` lorsque tous
    ses entretiens actifs sont réalisés. N'effectue aucun `commit()` (`flush()` uniquement).
    """
    assignment = session.exec(
        select(EvaluationAssignment)
        .where(
            EvaluationAssignment.entretien_id == entretien_id,
            EvaluationAssignment.evaluator_id == evaluator_id,
            col(EvaluationAssignment.status).in_([s.value for s in ACTIVE_ASSIGNMENT_STATUSES]),
        )
        .with_for_update()
    ).first()
    if assignment is None:
        return False

    assignment.status = EvaluationAssignmentStatus.SOUMISE.value
    session.add(assignment)
    session.flush()

    remaining_active = session.exec(
        select(EvaluationAssignment.id).where(
            EvaluationAssignment.entretien_id == entretien_id,
            col(EvaluationAssignment.status).in_([s.value for s in ACTIVE_ASSIGNMENT_STATUSES]),
        )
    ).first()
    if remaining_active is not None:
        return False

    entretien = session.get(Entretien, entretien_id)
    if entretien is not None and entretien.statut != StatutEntretien.ANNULE.value:
        entretien.statut = StatutEntretien.REALISE.value
        session.add(entretien)
        session.flush()

        pending_interview = session.exec(
            select(Entretien.id).where(
                Entretien.candidature_id == entretien.candidature_id,
                col(Entretien.statut).notin_(
                    [StatutEntretien.ANNULE.value, StatutEntretien.REALISE.value]
                ),
            )
        ).first()
        if pending_interview is None:
            sync_candidature_status_from_entretien(
                session,
                candidature_id=entretien.candidature_id,
                target_status=StatutCandidature.EVALUEE,
                actor_id=evaluator_id,
                commentaire=f"Évaluation(s) soumise(s) pour l'entretien #{entretien_id}.",
            )
    return True


def list_entretien_summaries_by_scope(
    session: Session,
    *,
    offre_id: int | None = None,
    offre_ids: Sequence[int] | None = None,
    candidature_id: int | None = None,
    entretien_ids: Sequence[int] | None = None,
    evaluator_id: int | None = None,
) -> list[EntretienSummaryForEvaluation]:
    """Retourne les métadonnées d'entretiens filtrées pour le module `evaluations`."""
    if offre_ids is not None and len(offre_ids) == 0:
        return []
    if entretien_ids is not None and len(entretien_ids) == 0:
        return []

    conditions: list[Any] = []
    if offre_id is not None:
        conditions.append(Entretien.offre_id == offre_id)
    if offre_ids is not None:
        conditions.append(col(Entretien.offre_id).in_(offre_ids))
    if candidature_id is not None:
        conditions.append(Entretien.candidature_id == candidature_id)
    if entretien_ids is not None:
        conditions.append(col(Entretien.id).in_(entretien_ids))
    if evaluator_id is not None:
        subq = (
            select(EvaluationAssignment.entretien_id)
            .where(EvaluationAssignment.evaluator_id == evaluator_id)
            .distinct()
        )
        conditions.append(col(Entretien.id).in_(subq))

    rows = list(
        session.exec(select(Entretien).where(*conditions).order_by(col(Entretien.id).asc())).all()
    )
    if not rows:
        return []

    found_ids = [_require_id(item.id, "entretien") for item in rows]
    assign_rows = session.exec(
        select(EvaluationAssignment)
        .where(col(EvaluationAssignment.entretien_id).in_(found_ids))
        .order_by(col(EvaluationAssignment.id).asc())
    ).all()
    criteres_by_eid: dict[int, dict[int, tuple[int, ...]]] = defaultdict(dict)
    for assign in assign_rows:
        # Garde la dernière affectation non révoquée en priorité.
        if (
            assign.evaluator_id not in criteres_by_eid[assign.entretien_id]
            or assign.status != EvaluationAssignmentStatus.REVOQUEE.value
        ):
            criteres_by_eid[assign.entretien_id][assign.evaluator_id] = tuple(
                int(c) for c in assign.critere_ids
            )

    return [
        EntretienSummaryForEvaluation(
            entretien_id=_require_id(item.id, "entretien"),
            candidature_id=item.candidature_id,
            offre_id=item.offre_id,
            offre_version_id=item.offre_version_id,
            statut=StatutEntretien(item.statut),
            assigned_criteres_by_evaluator=criteres_by_eid.get(
                _require_id(item.id, "entretien"), {}
            ),
        )
        for item in rows
    ]


def get_entretien_notification_details(
    session: Session,
    entretien_id: int,
) -> EntretienNotificationDetails | None:
    """Retourne les informations d'un entretien + ses plages proposées actives pour les emails."""
    entretien = session.get(Entretien, entretien_id)
    if entretien is None:
        return None

    slot_rows = session.exec(
        select(ProposedSlot)
        .where(
            ProposedSlot.entretien_id == entretien_id,
            ProposedSlot.statut == StatutProposedSlot.PROPOSE.value,
        )
        .order_by(
            col(ProposedSlot.is_primary).desc(),
            col(ProposedSlot.debut).asc(),
            col(ProposedSlot.id).asc(),
        )
    ).all()

    return EntretienNotificationDetails(
        entretien_id=_require_id(entretien.id, "entretien"),
        candidature_id=entretien.candidature_id,
        offre_id=entretien.offre_id,
        type=TypeEntretien(entretien.type),
        duree_minutes=entretien.duree_minutes,
        modalite=ModaliteEntretien(entretien.modalite),
        lieu_ou_lien=entretien.lieu_ou_lien,
        debut=entretien.debut,
        fin=entretien.fin,
        statut=StatutEntretien(entretien.statut),
        consignes_candidat=entretien.consignes_candidat,
        proposed_slots=tuple(
            EntretienNotificationSlot(
                debut=s.debut,
                fin=s.fin,
                is_primary=s.is_primary,
            )
            for s in slot_rows
        ),
    )


def revoke_evaluator_assignments_for_offre(session: Session, offre_id: int) -> int:
    """Révoque toutes les affectations évaluateurs actives d'une offre lors de sa clôture."""
    entretien_ids = [
        int(eid)
        for eid in session.exec(select(Entretien.id).where(Entretien.offre_id == offre_id)).all()
        if eid is not None
    ]
    if not entretien_ids:
        return 0

    active_values = [status_item.value for status_item in ACTIVE_ASSIGNMENT_STATUSES]
    assignments = session.exec(
        select(EvaluationAssignment).where(
            col(EvaluationAssignment.entretien_id).in_(entretien_ids),
            col(EvaluationAssignment.status).in_(active_values),
        )
    ).all()
    for assign in assignments:
        assign.status = EvaluationAssignmentStatus.REVOQUEE.value
        session.add(assign)
    if assignments:
        session.flush()
    return len(assignments)
