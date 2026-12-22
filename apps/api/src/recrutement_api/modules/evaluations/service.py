"""Logique métier du module évaluations versionnées (Étape 7, RG-23 & cloisonnement ABAC).

Garanties clés :
- Un évaluateur ne peut remplir que sa propre grille sur un entretien qui lui est activement
  assigné (`403` sinon, ou si campagne clôturée / affectation révoquée).
- `PUT /api/entretiens/{id}/evaluation` enregistre un brouillon privé (UI et copilote A9 :
  observations structurées possibles avant la saisie humaine des notes 1..5).
- `POST /api/entretiens/{id}/evaluation/soumettre` applique RG-23 (note 1..5 + observation non
  vide pour chaque critère assigné + `appreciation_generale` + `recommandation`), fige
  définitivement `grille_version_id`, passe `evaluation_assignment.status = 'SOUMISE'`
  (révoquant immédiatement l'accès CV ABAC de BE-07) et journalise dans `audit_logs`.
- Zéro import de `models.py` d'un autre module (cf. `CONTRIBUTING.md`).
"""

from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func
from sqlmodel import Session, col, select

from recrutement_api.modules.audit import AuditActor, record_audit_event
from recrutement_api.modules.auth import AuthenticatedUser, UserRole
from recrutement_api.modules.demandes import (
    DemandeCritereRead,
    get_fiche_version_criteres,
    get_fiche_version_numero_map,
    list_manager_demande_ids,
)
from recrutement_api.modules.entretiens import (
    EntretienEvaluationContext,
    EntretienSummaryForEvaluation,
    EvaluationAssignmentStatus,
    StatutEntretien,
    get_entretien_evaluation_context,
    list_entretien_summaries_by_scope,
    mark_assignment_in_progress,
    mark_assignment_submitted,
)
from recrutement_api.modules.evaluations.errors import (
    EvaluationConflictError,
    EvaluationForbiddenError,
    EvaluationNotFoundError,
    EvaluationValidationError,
)
from recrutement_api.modules.evaluations.models import (
    Evaluation,
    EvaluationNote,
    RecommandationEvaluation,
    StatutEvaluation,
    utcnow,
)
from recrutement_api.modules.evaluations.schemas import (
    EvaluationDraftUpsert,
    EvaluationListRead,
    EvaluationNoteInput,
    EvaluationNoteRead,
    EvaluationRead,
    EvaluationSubmitRequest,
)
from recrutement_api.modules.offres import (
    get_offre_audit_context,
    get_offre_notification_info,
    list_offre_ids_by_demande_ids,
    resolve_grille_version_id,
)

MAX_PAGE_SIZE = 100

FULL_EVALUATION_READ_ROLES: frozenset[UserRole] = frozenset(
    {
        UserRole.DRH,
        UserRole.RECRUTEUR,
        UserRole.EVALUATEUR_INTERNE,
        UserRole.ADMIN,
    }
)


def _require_id(entity_id: int | None, label: str) -> int:
    if entity_id is None:
        raise RuntimeError(f"Identifiant manquant après persistance de '{label}'.")
    return entity_id


def _audit_actor(user: AuthenticatedUser) -> AuditActor:
    return AuditActor(user_id=user.id, role=user.role.value, email=user.email)


def _assert_evaluator_can_edit(
    session: Session,
    current_user: AuthenticatedUser,
    entretien_id: int,
) -> EntretienEvaluationContext:
    """Vérifie qu'un évaluateur est activement assigné et peut éditer/soumettre sa grille."""
    ctx = get_entretien_evaluation_context(session, entretien_id, current_user.id)
    if ctx is None:
        raise EvaluationNotFoundError(
            f"Entretien {entretien_id} introuvable.",
            code="INTERVIEW_NOT_FOUND",
        )

    if current_user.role == UserRole.CANDIDAT or ctx.assignment_id is None:
        raise EvaluationForbiddenError(
            "Accès interdit : cet entretien ne vous est pas assigné.",
            code="EVALUATOR_NOT_ASSIGNED",
        )

    if ctx.assignment_status == EvaluationAssignmentStatus.REVOQUEE:
        raise EvaluationForbiddenError(
            "Accès interdit : votre affectation sur cet entretien a été révoquée.",
            code="ASSIGNMENT_REVOKED",
        )

    if ctx.entretien_statut == StatutEntretien.ANNULE:
        raise EvaluationConflictError(
            "Impossible de remplir une grille pour un entretien annulé.",
            code="INTERVIEW_CANCELLED",
        )

    if ctx.offre_id is not None:
        offre_info = get_offre_notification_info(session, ctx.offre_id)
        if offre_info is not None and offre_info.is_closed:
            raise EvaluationForbiddenError(
                "Accès interdit : la campagne de recrutement est clôturée.",
                code="CAMPAIGN_CLOSED",
            )

    if ctx.assignment_status == EvaluationAssignmentStatus.SOUMISE:
        raise EvaluationConflictError(
            "Cette grille d'évaluation a déjà été soumise et est verrouillée.",
            code="EVALUATION_ALREADY_SUBMITTED",
        )

    return ctx


def _resolve_grille_version(
    session: Session,
    *,
    ctx: EntretienEvaluationContext,
    existing: Evaluation | None,
) -> int:
    """Conserve la `grille_version_id` déjà figée, sinon la résout depuis la version d'entretien."""
    if existing is not None:
        return existing.grille_version_id

    resolved = resolve_grille_version_id(
        session,
        offre_id=ctx.offre_id,
        offre_version_id=ctx.offre_version_id,
    )
    if resolved is None:
        raise EvaluationValidationError(
            "Impossible de déterminer la version de grille figée pour cet entretien.",
            code="GRILLE_VERSION_UNRESOLVED",
            field="grille_version_id",
        )
    return resolved


def _resolve_required_criteres(
    session: Session,
    *,
    ctx: EntretienEvaluationContext,
    grille_version_id: int,
) -> tuple[list[int], dict[int, DemandeCritereRead]]:
    """Détermine la liste ordonnée des critères attendus pour l'évaluateur sur cette version."""
    all_criteres = get_fiche_version_criteres(session, grille_version_id)
    criteres_by_id = {c.id: c for c in all_criteres}

    if ctx.assigned_critere_ids:
        required_ids = list(dict.fromkeys(ctx.assigned_critere_ids))
        return required_ids, criteres_by_id

    evaluable_criteres = get_fiche_version_criteres(session, grille_version_id, evaluable=True)
    fallback_list = evaluable_criteres if evaluable_criteres else all_criteres
    required_ids = [c.id for c in fallback_list]
    return required_ids, criteres_by_id


def _validate_note_criteres_allowed(
    notes: Sequence[EvaluationNoteInput],
    allowed_critere_ids: Sequence[int],
) -> None:
    allowed_set = set(allowed_critere_ids)
    unassigned = [item.critere_id for item in notes if item.critere_id not in allowed_set]
    if unassigned:
        raise EvaluationValidationError(
            f"Critère(s) non assigné(s) à cet évaluateur : {unassigned}.",
            code="UNASSIGNED_CRITERION",
            field="notes",
            details={
                "unassigned_critere_ids": unassigned,
                "assigned_critere_ids": list(allowed_critere_ids),
            },
        )


def _replace_evaluation_notes(
    session: Session,
    *,
    evaluation_id: int,
    notes: Sequence[EvaluationNoteInput],
) -> None:
    existing_notes = list(
        session.exec(
            select(EvaluationNote).where(EvaluationNote.evaluation_id == evaluation_id)
        ).all()
    )
    existing_by_cid = {row.critere_id: row for row in existing_notes}
    incoming_by_cid = {item.critere_id: item for item in notes}

    for cid, existing_row in existing_by_cid.items():
        if cid not in incoming_by_cid:
            session.delete(existing_row)

    for cid, note_in in incoming_by_cid.items():
        if cid in existing_by_cid:
            row = existing_by_cid[cid]
            row.note = note_in.note
            row.observation = note_in.observation
            session.add(row)
        else:
            session.add(
                EvaluationNote(
                    evaluation_id=evaluation_id,
                    critere_id=cid,
                    note=note_in.note,
                    observation=note_in.observation,
                )
            )
    session.flush()


def _hydrate_evaluations(
    session: Session,
    evaluations: Sequence[Evaluation],
    *,
    summary_by_entretien: dict[int, EntretienSummaryForEvaluation] | None = None,
) -> list[EvaluationRead]:
    """Hydrate notes, libellés de critères et numéros de version en requêtes bornées (zéro N+1)."""
    if not evaluations:
        return []

    eval_ids = [_require_id(item.id, "evaluations") for item in evaluations]
    entretien_ids = sorted({item.entretien_id for item in evaluations})
    grille_version_ids = sorted({item.grille_version_id for item in evaluations})

    if summary_by_entretien is None:
        summaries = list_entretien_summaries_by_scope(session, entretien_ids=entretien_ids)
        summary_by_entretien = {s.entretien_id: s for s in summaries}

    version_numeros = get_fiche_version_numero_map(session, grille_version_ids)

    criteres_by_version: dict[int, dict[int, DemandeCritereRead]] = {}
    for gv_id in grille_version_ids:
        criteres_by_version[gv_id] = {c.id: c for c in get_fiche_version_criteres(session, gv_id)}

    note_rows = session.exec(
        select(EvaluationNote)
        .where(col(EvaluationNote.evaluation_id).in_(eval_ids))
        .order_by(col(EvaluationNote.critere_id).asc())
    ).all()
    notes_by_eval: dict[int, list[EvaluationNote]] = defaultdict(list)
    for note_row in note_rows:
        notes_by_eval[note_row.evaluation_id].append(note_row)

    results: list[EvaluationRead] = []
    for item in evaluations:
        eid = _require_id(item.id, "evaluations")
        summary = summary_by_entretien.get(item.entretien_id)
        candidature_id = summary.candidature_id if summary is not None else 0
        offre_id = summary.offre_id if summary is not None else None
        assigned_criteres = (
            list(summary.assigned_criteres_by_evaluator.get(item.evaluator_id, ()))
            if summary is not None
            else []
        )
        crit_map = criteres_by_version.get(item.grille_version_id, {})

        hydrated_notes: list[EvaluationNoteRead] = []
        for note_row in notes_by_eval.get(eid, []):
            crit_meta = crit_map.get(note_row.critere_id)
            hydrated_notes.append(
                EvaluationNoteRead(
                    critere_id=note_row.critere_id,
                    critere_libelle=crit_meta.libelle if crit_meta else None,
                    categorie=crit_meta.categorie.value if crit_meta else None,
                    poids=crit_meta.poids if crit_meta else None,
                    rang=crit_meta.rang if crit_meta else None,
                    note=note_row.note,
                    observation=note_row.observation,
                )
            )
        hydrated_notes.sort(key=lambda n: (n.rang if n.rang is not None else 9999, n.critere_id))

        statut_enum = StatutEvaluation(item.statut)
        results.append(
            EvaluationRead(
                id=eid,
                entretien_id=item.entretien_id,
                candidature_id=candidature_id,
                offre_id=offre_id,
                evaluator_id=item.evaluator_id,
                grille_version_id=item.grille_version_id,
                grille_version_numero=version_numeros.get(item.grille_version_id),
                statut=statut_enum,
                appreciation_generale=item.appreciation_generale,
                recommandation=(
                    RecommandationEvaluation(item.recommandation)
                    if item.recommandation is not None
                    else None
                ),
                soumise_le=item.soumise_le,
                created_at=item.created_at,
                updated_at=item.updated_at,
                assigned_critere_ids=assigned_criteres,
                notes=hydrated_notes,
                cv_access_revoked=(statut_enum == StatutEvaluation.SOUMISE),
            )
        )
    return results


# ---------------------------------------------------------------------------
# 1. Brouillon (`PUT /api/entretiens/{id}/evaluation`) — UI & Copilote A9
# ---------------------------------------------------------------------------


def save_evaluation_draft(
    session: Session,
    current_user: AuthenticatedUser,
    entretien_id: int,
    payload: EvaluationDraftUpsert,
) -> EvaluationRead:
    """Enregistre ou met à jour le brouillon privé de la grille de l'évaluateur."""
    ctx = _assert_evaluator_can_edit(session, current_user, entretien_id)

    demande_id: int | None = None
    if ctx.offre_id is not None:
        demande_id, _ = get_offre_audit_context(session, ctx.offre_id)

    try:
        existing = session.exec(
            select(Evaluation)
            .where(
                Evaluation.entretien_id == entretien_id,
                Evaluation.evaluator_id == current_user.id,
            )
            .with_for_update()
        ).first()

        if existing is not None and existing.statut == StatutEvaluation.SOUMISE.value:
            raise EvaluationConflictError(
                "Cette grille d'évaluation a déjà été soumise et ne peut plus être modifiée.",
                code="EVALUATION_ALREADY_SUBMITTED",
            )

        grille_version_id = _resolve_grille_version(session, ctx=ctx, existing=existing)
        required_critere_ids, _ = _resolve_required_criteres(
            session,
            ctx=ctx,
            grille_version_id=grille_version_id,
        )
        _validate_note_criteres_allowed(payload.notes, required_critere_ids)

        now = utcnow()
        if existing is None:
            evaluation = Evaluation(
                entretien_id=entretien_id,
                evaluator_id=current_user.id,
                grille_version_id=grille_version_id,
                statut=StatutEvaluation.BROUILLON.value,
                appreciation_generale=payload.appreciation_generale,
                recommandation=(
                    payload.recommandation.value if payload.recommandation is not None else None
                ),
                soumise_le=None,
                created_at=now,
                updated_at=now,
            )
            session.add(evaluation)
            session.flush()
        else:
            evaluation = existing
            evaluation.appreciation_generale = payload.appreciation_generale
            evaluation.recommandation = (
                payload.recommandation.value if payload.recommandation is not None else None
            )
            evaluation.updated_at = now
            session.add(evaluation)
            session.flush()

        evaluation_id = _require_id(evaluation.id, "evaluations")
        _replace_evaluation_notes(session, evaluation_id=evaluation_id, notes=payload.notes)

        mark_assignment_in_progress(
            session,
            entretien_id=entretien_id,
            evaluator_id=current_user.id,
        )

        record_audit_event(
            session,
            action="evaluation.brouillon_enregistre",
            entity_type="evaluation",
            entity_id=evaluation_id,
            actor=_audit_actor(current_user),
            old_status=StatutEvaluation.BROUILLON.value if existing is not None else None,
            new_status=StatutEvaluation.BROUILLON.value,
            demande_id=demande_id,
            offre_id=ctx.offre_id,
            fiche_version_id=grille_version_id,
            via_ia=payload.via_ia,
            metadata={
                "entretien_id": entretien_id,
                "candidature_id": ctx.candidature_id,
                "grille_version_id": grille_version_id,
                "notes_count": len(payload.notes),
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    refreshed = session.get(Evaluation, evaluation_id)
    if refreshed is None:
        raise RuntimeError(f"Évaluation {evaluation_id} introuvable après persistance.")
    return _hydrate_evaluations(session, [refreshed])[0]


# ---------------------------------------------------------------------------
# 2. Soumission définitive (`POST /api/entretiens/{id}/evaluation/soumettre`)
# ---------------------------------------------------------------------------


def submit_evaluation(
    session: Session,
    current_user: AuthenticatedUser,
    entretien_id: int,
    payload: EvaluationSubmitRequest | None = None,
) -> EvaluationRead:
    """Valide RG-23, fige `grille_version_id`, soumet la grille et révoque l'accès CV ABAC."""
    ctx = _assert_evaluator_can_edit(session, current_user, entretien_id)

    demande_id: int | None = None
    if ctx.offre_id is not None:
        demande_id, _ = get_offre_audit_context(session, ctx.offre_id)

    try:
        existing = session.exec(
            select(Evaluation)
            .where(
                Evaluation.entretien_id == entretien_id,
                Evaluation.evaluator_id == current_user.id,
            )
            .with_for_update()
        ).first()

        if existing is not None and existing.statut == StatutEvaluation.SOUMISE.value:
            raise EvaluationConflictError(
                "Cette grille d'évaluation a déjà été soumise et ne peut plus être modifiée.",
                code="EVALUATION_ALREADY_SUBMITTED",
            )

        grille_version_id = _resolve_grille_version(session, ctx=ctx, existing=existing)
        required_critere_ids, _ = _resolve_required_criteres(
            session,
            ctx=ctx,
            grille_version_id=grille_version_id,
        )
        if not required_critere_ids:
            raise EvaluationValidationError(
                "Aucun critère n'est associé à cette grille d'évaluation.",
                code="NO_CRITERIA_ASSIGNED",
                field="notes",
            )

        # Détermine les notes et champs finaux (fusion optionnelle payload + brouillon existant).
        if payload is not None and payload.notes is not None:
            _validate_note_criteres_allowed(payload.notes, required_critere_ids)
            effective_notes: list[EvaluationNoteInput] = list(payload.notes)
        elif existing is not None and existing.id is not None:
            stored_notes = session.exec(
                select(EvaluationNote).where(EvaluationNote.evaluation_id == existing.id)
            ).all()
            effective_notes = [
                EvaluationNoteInput(
                    critere_id=row.critere_id,
                    note=row.note,
                    observation=row.observation,
                )
                for row in stored_notes
            ]
        else:
            effective_notes = []

        final_appreciation = (
            payload.appreciation_generale
            if payload is not None and payload.appreciation_generale is not None
            else (existing.appreciation_generale if existing is not None else None)
        )
        if final_appreciation is not None:
            final_appreciation = final_appreciation.strip() or None

        final_recommandation: RecommandationEvaluation | None
        if payload is not None and payload.recommandation is not None:
            final_recommandation = payload.recommandation
        elif existing is not None and existing.recommandation is not None:
            final_recommandation = RecommandationEvaluation(existing.recommandation)
        else:
            final_recommandation = None

        # RG-23 : contrôle strict de complétude avant toute persistance ou révocation.
        notes_by_cid = {item.critere_id: item for item in effective_notes}
        missing_critere_ids: list[int] = []
        missing_note_critere_ids: list[int] = []
        missing_observation_critere_ids: list[int] = []

        for cid in required_critere_ids:
            item = notes_by_cid.get(cid)
            if item is None:
                missing_critere_ids.append(cid)
                continue
            if item.note is None or not (1 <= item.note <= 5):
                missing_note_critere_ids.append(cid)
            if not item.observation.strip():
                missing_observation_critere_ids.append(cid)

        missing_fields: list[str] = []
        if not final_appreciation:
            missing_fields.append("appreciation_generale")
        if final_recommandation is None:
            missing_fields.append("recommandation")

        if (
            missing_critere_ids
            or missing_note_critere_ids
            or missing_observation_critere_ids
            or missing_fields
        ):
            raise EvaluationValidationError(
                "RG-23 : la grille d'évaluation est incomplète. Chaque critère assigné doit "
                "comporter une note (1 à 5) et une observation non vide, ainsi qu'une "
                "appréciation générale et une recommandation.",
                code="EVALUATION_INCOMPLETE",
                field="notes"
                if (
                    missing_critere_ids
                    or missing_note_critere_ids
                    or missing_observation_critere_ids
                )
                else missing_fields[0],
                details={
                    "missing_critere_ids": missing_critere_ids,
                    "missing_note_critere_ids": missing_note_critere_ids,
                    "missing_observation_critere_ids": missing_observation_critere_ids,
                    "missing_fields": missing_fields,
                },
            )

        if final_recommandation is None:
            raise RuntimeError("Recommandation manquante après validation RG-23.")
        now = utcnow()
        old_status = existing.statut if existing is not None else StatutEvaluation.BROUILLON.value

        if existing is None:
            evaluation = Evaluation(
                entretien_id=entretien_id,
                evaluator_id=current_user.id,
                grille_version_id=grille_version_id,
                statut=StatutEvaluation.SOUMISE.value,
                appreciation_generale=final_appreciation,
                recommandation=final_recommandation.value,
                soumise_le=now,
                created_at=now,
                updated_at=now,
            )
            session.add(evaluation)
            session.flush()
        else:
            evaluation = existing
            evaluation.appreciation_generale = final_appreciation
            evaluation.recommandation = final_recommandation.value
            evaluation.statut = StatutEvaluation.SOUMISE.value
            evaluation.soumise_le = now
            evaluation.updated_at = now
            session.add(evaluation)
            session.flush()

        evaluation_id = _require_id(evaluation.id, "evaluations")
        _replace_evaluation_notes(session, evaluation_id=evaluation_id, notes=effective_notes)

        # Passe `evaluation_assignment.status = 'SOUMISE'` -> révocation immédiate de l'accès CV !
        all_submitted = mark_assignment_submitted(
            session,
            entretien_id=entretien_id,
            evaluator_id=current_user.id,
        )

        record_audit_event(
            session,
            action="evaluation.soumise",
            entity_type="evaluation",
            entity_id=evaluation_id,
            actor=_audit_actor(current_user),
            old_status=old_status,
            new_status=StatutEvaluation.SOUMISE.value,
            demande_id=demande_id,
            offre_id=ctx.offre_id,
            fiche_version_id=grille_version_id,
            metadata={
                "entretien_id": entretien_id,
                "candidature_id": ctx.candidature_id,
                "grille_version_id": grille_version_id,
                "recommandation": final_recommandation.value,
                "notes_count": len(effective_notes),
                "cv_access_revoked": True,
                "entretien_realise": all_submitted,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    refreshed = session.get(Evaluation, evaluation_id)
    if refreshed is None:
        raise RuntimeError(f"Évaluation {evaluation_id} introuvable après soumission.")
    return _hydrate_evaluations(session, [refreshed])[0]


# ---------------------------------------------------------------------------
# 3. Consultation cloisonnée & détection de divergence de versions (Samira / A8)
# ---------------------------------------------------------------------------


def get_my_evaluation(
    session: Session,
    current_user: AuthenticatedUser,
    entretien_id: int,
) -> EvaluationRead:
    """Retourne la grille (brouillon ou soumise) de l'évaluateur connecté pour un entretien."""
    ctx = get_entretien_evaluation_context(session, entretien_id, current_user.id)
    if ctx is None:
        raise EvaluationNotFoundError(
            f"Entretien {entretien_id} introuvable.",
            code="INTERVIEW_NOT_FOUND",
        )
    if current_user.role == UserRole.CANDIDAT or ctx.assignment_id is None:
        raise EvaluationForbiddenError(
            "Accès interdit : vous n'êtes pas assigné à cet entretien.",
            code="EVALUATOR_NOT_ASSIGNED",
        )

    evaluation = session.exec(
        select(Evaluation).where(
            Evaluation.entretien_id == entretien_id,
            Evaluation.evaluator_id == current_user.id,
        )
    ).first()
    if evaluation is None:
        raise EvaluationNotFoundError(
            f"Aucune grille enregistrée pour l'entretien {entretien_id}.",
            code="EVALUATION_NOT_FOUND",
        )
    return _hydrate_evaluations(session, [evaluation])[0]


def list_entretien_evaluations(
    session: Session,
    current_user: AuthenticatedUser,
    entretien_id: int,
) -> EvaluationListRead:
    """Liste les évaluations d'un entretien en respectant le cloisonnement et les brouillons."""
    if current_user.role == UserRole.CANDIDAT:
        raise EvaluationForbiddenError(
            "Accès interdit : les candidats ne peuvent pas consulter les grilles d'évaluation.",
            code="ROLE_FORBIDDEN",
        )

    ctx = get_entretien_evaluation_context(session, entretien_id, current_user.id)
    if ctx is None:
        raise EvaluationNotFoundError(
            f"Entretien {entretien_id} introuvable.",
            code="INTERVIEW_NOT_FOUND",
        )

    conditions: list[Any] = [Evaluation.entretien_id == entretien_id]

    if current_user.role == UserRole.EVALUATEUR:
        if ctx.assignment_id is None:
            raise EvaluationForbiddenError(
                "Accès interdit : cet entretien ne vous est pas assigné.",
                code="EVALUATOR_NOT_ASSIGNED",
            )
        conditions.append(Evaluation.evaluator_id == current_user.id)
    elif current_user.role == UserRole.MANAGER:
        demande_ids = list_manager_demande_ids(session, current_user.id)
        allowed_offre_ids = set(list_offre_ids_by_demande_ids(session, demande_ids))
        if ctx.offre_id is None or ctx.offre_id not in allowed_offre_ids:
            raise EvaluationForbiddenError(
                "Accès interdit : cet entretien n'appartient pas à vos demandes.",
                code="INTERVIEW_OUT_OF_SCOPE",
            )
        conditions.append(Evaluation.statut == StatutEvaluation.SOUMISE.value)
    elif current_user.role in FULL_EVALUATION_READ_ROLES:
        # Les brouillons restent strictement privés à leur évaluateur.
        conditions.append(
            (col(Evaluation.statut) == StatutEvaluation.SOUMISE.value)
            | (col(Evaluation.evaluator_id) == current_user.id)
        )
    else:
        raise EvaluationForbiddenError()

    rows = list(
        session.exec(
            select(Evaluation)
            .where(*conditions)
            .order_by(col(Evaluation.created_at).desc(), col(Evaluation.id).desc())
        ).all()
    )
    items = _hydrate_evaluations(session, rows)
    distinct_versions = sorted({item.grille_version_id for item in items})
    return EvaluationListRead(
        items=items,
        total=len(items),
        limit=MAX_PAGE_SIZE,
        offset=0,
        distinct_grille_version_ids=distinct_versions,
        version_divergence_detected=len(distinct_versions) > 1,
    )


def list_evaluations(
    session: Session,
    current_user: AuthenticatedUser,
    *,
    offre_id: int | None = None,
    candidature_id: int | None = None,
    entretien_id: int | None = None,
    statut: StatutEvaluation | None = None,
    limit: int = 50,
    offset: int = 0,
) -> EvaluationListRead:
    """Liste paginée des évaluations (détecte les divergences de `grille_version_id`)."""
    if current_user.role == UserRole.CANDIDAT:
        raise EvaluationForbiddenError(
            "Accès interdit : les candidats ne peuvent pas consulter les grilles d'évaluation.",
            code="ROLE_FORBIDDEN",
        )

    bounded_limit = max(1, min(limit, MAX_PAGE_SIZE))
    bounded_offset = max(0, offset)

    manager_offre_ids: list[int] | None = None
    if current_user.role == UserRole.MANAGER:
        demande_ids = list_manager_demande_ids(session, current_user.id)
        manager_offre_ids = list_offre_ids_by_demande_ids(session, demande_ids)
        if not manager_offre_ids:
            return EvaluationListRead(items=[], total=0, limit=bounded_limit, offset=bounded_offset)
        if offre_id is not None and offre_id not in manager_offre_ids:
            raise EvaluationForbiddenError(
                "Accès interdit : cette offre n'appartient pas à vos demandes.",
                code="OFFRE_OUT_OF_SCOPE",
            )
    elif current_user.role not in (FULL_EVALUATION_READ_ROLES | {UserRole.EVALUATEUR}):
        raise EvaluationForbiddenError()

    # Filtre via les entretiens si offre_id / candidature_id / manager scope sont demandés.
    scoped_entretien_ids: list[int] | None = None
    summary_map: dict[int, EntretienSummaryForEvaluation] | None = None
    if (
        offre_id is not None
        or candidature_id is not None
        or entretien_id is not None
        or manager_offre_ids is not None
    ):
        summaries = list_entretien_summaries_by_scope(
            session,
            offre_id=offre_id,
            offre_ids=manager_offre_ids if offre_id is None else None,
            candidature_id=candidature_id,
            entretien_ids=[entretien_id] if entretien_id is not None else None,
        )
        if not summaries:
            return EvaluationListRead(items=[], total=0, limit=bounded_limit, offset=bounded_offset)
        scoped_entretien_ids = [s.entretien_id for s in summaries]
        summary_map = {s.entretien_id: s for s in summaries}

    conditions: list[Any] = []
    if scoped_entretien_ids is not None:
        conditions.append(col(Evaluation.entretien_id).in_(scoped_entretien_ids))

    if current_user.role == UserRole.EVALUATEUR:
        conditions.append(Evaluation.evaluator_id == current_user.id)
    elif current_user.role == UserRole.MANAGER:
        conditions.append(Evaluation.statut == StatutEvaluation.SOUMISE.value)
    else:
        conditions.append(
            (col(Evaluation.statut) == StatutEvaluation.SOUMISE.value)
            | (col(Evaluation.evaluator_id) == current_user.id)
        )

    if statut is not None:
        conditions.append(Evaluation.statut == statut.value)

    total = int(session.exec(select(func.count()).select_from(Evaluation).where(*conditions)).one())
    if total == 0:
        return EvaluationListRead(items=[], total=0, limit=bounded_limit, offset=bounded_offset)

    distinct_versions_rows = session.exec(
        select(Evaluation.grille_version_id).where(*conditions).distinct()
    ).all()
    distinct_versions = sorted(int(v) for v in distinct_versions_rows if v is not None)

    rows = list(
        session.exec(
            select(Evaluation)
            .where(*conditions)
            .order_by(col(Evaluation.created_at).desc(), col(Evaluation.id).desc())
            .offset(bounded_offset)
            .limit(bounded_limit)
        ).all()
    )
    items = _hydrate_evaluations(session, rows, summary_by_entretien=summary_map)
    return EvaluationListRead(
        items=items,
        total=total,
        limit=bounded_limit,
        offset=bounded_offset,
        distinct_grille_version_ids=distinct_versions,
        version_divergence_detected=len(distinct_versions) > 1,
    )


def list_submitted_evaluations_by_offre(
    session: Session,
    offre_id: int,
) -> list[EvaluationRead]:
    """Helper inter-modules en lecture seule pour la synthèse A8 et `decisions` (Étape 8)."""
    summaries = list_entretien_summaries_by_scope(session, offre_id=offre_id)
    if not summaries:
        return []
    summary_map = {s.entretien_id: s for s in summaries}
    rows = list(
        session.exec(
            select(Evaluation)
            .where(
                col(Evaluation.entretien_id).in_(list(summary_map.keys())),
                Evaluation.statut == StatutEvaluation.SOUMISE.value,
            )
            .order_by(col(Evaluation.soumise_le).asc(), col(Evaluation.id).asc())
        ).all()
    )
    return _hydrate_evaluations(session, rows, summary_by_entretien=summary_map)
