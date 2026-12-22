"""Règles métier des Étapes 8 & 9 : synthèse, divergences, double validation et arbitrage DRH."""

from collections import Counter, defaultdict
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlmodel import Session, col, select

from recrutement_api.modules.decisions.errors import (
    DecisionConflictError,
    DecisionForbiddenError,
    DecisionNotFoundError,
    DecisionValidationError,
)
from recrutement_api.modules.decisions.models import (
    TERMINAL_DECISION_STATUSES,
    Decision,
    DecisionMode,
    DecisionOpinion,
    DecisionStatus,
    OpinionRole,
    OpinionType,
    Synthese,
    utcnow,
)
from recrutement_api.modules.decisions.ports import (
    AuditEntryPayload,
    AuthenticatedActor,
    DecisionNotificationPayload,
    DecisionPorts,
    EvaluationSnapshot,
    OfferSnapshot,
    RealizedInterviewSnapshot,
)
from recrutement_api.modules.decisions.schemas import (
    AvisDecisionCreate,
    CandidateCriterionScore,
    CandidateSummary,
    ClotureAction,
    ClotureDecisionRequest,
    ClotureDecisionResponse,
    CriterionSummary,
    DecisionOpinionRead,
    DecisionRead,
    SyntheseRead,
    SyntheseTransmettreResponse,
    VersionMismatchDetail,
)

# Divergence jugée significative quand deux évaluations s'écartent d'au moins 2 points (sur 5).
SCORE_SPREAD_ALERT_THRESHOLD = 2

SYNTHESE_READ_ROLES: frozenset[str] = frozenset({"recruteur", "drh", "manager", "admin"})
DECISION_READ_ROLES: frozenset[str] = frozenset({"drh", "manager", "recruteur", "admin"})
OPINION_ALLOWED_ROLES: frozenset[str] = frozenset({"drh", "manager"})
CLOSED_OFFER_STATUSES: frozenset[str] = frozenset(
    {"CLOTUREE_RETENUE", "CLOTUREE_SANS_SUITE", "REFUSEE"}
)
SKIP_REJECTION_CANDIDATE_STATUSES: frozenset[str] = frozenset({"ECARTEE", "NON_RETENUE", "RETENUE"})


def _round2(value: float | Decimal) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _require_role(actor: AuthenticatedActor, allowed_roles: frozenset[str]) -> None:
    if actor.role not in allowed_roles:
        raise DecisionForbiddenError(
            "Vous n'avez pas les droits requis pour effectuer cette action.",
            code="ROLE_FORBIDDEN",
        )


def _require_non_blank(value: str | None, *, message: str, code: str, field: str) -> str:
    if value is None or not value.strip():
        raise DecisionValidationError(message, code=code, field=field)
    return value.strip()


def _validate_unique_candidate_ids(candidature_ids: Sequence[int], *, field: str) -> list[int]:
    if len(set(candidature_ids)) != len(candidature_ids):
        raise DecisionValidationError(
            "La liste des candidatures contient des doublons.",
            code="DUPLICATE_CANDIDATURE_IDS",
            field=field,
        )
    return list(candidature_ids)


def _get_offer_or_404(session: Session, ports: DecisionPorts, offre_id: int) -> OfferSnapshot:
    offer = ports.offers.get_offer(session, offre_id)
    if offer is None:
        raise DecisionNotFoundError(f"Offre {offre_id} introuvable.", code="OFFRE_NOT_FOUND")
    return offer


def _get_decision_locked(
    session: Session,
    offre_id: int,
) -> Decision | None:
    # Verrou pessimiste (`FOR UPDATE`) pour sérialiser les révisions d'avis concurrentes.
    stmt = select(Decision).where(Decision.offre_id == offre_id).with_for_update()
    return session.exec(stmt).first()


def _require_id(entity_id: int | None, label: str) -> int:
    if entity_id is None:
        raise RuntimeError(f"Identifiant manquant après persistance de '{label}'.")
    return entity_id


def _get_latest_synthese(session: Session, offre_id: int) -> Synthese | None:
    stmt = (
        select(Synthese)
        .where(Synthese.offre_id == offre_id)
        .order_by(col(Synthese.transmise_le).desc(), col(Synthese.id).desc())
    )
    return session.exec(stmt).first()


def _list_opinions(session: Session, decision_id: int) -> list[DecisionOpinion]:
    stmt = (
        select(DecisionOpinion)
        .where(DecisionOpinion.decision_id == decision_id)
        .order_by(
            col(DecisionOpinion.created_at),
            col(DecisionOpinion.revision_number),
            col(DecisionOpinion.id),
        )
    )
    return list(session.exec(stmt).all())


def _latest_opinions_by_role(
    opinions: Sequence[DecisionOpinion],
) -> dict[OpinionRole, DecisionOpinion]:
    latest: dict[OpinionRole, DecisionOpinion] = {}
    for opinion in opinions:
        role = OpinionRole(opinion.role)
        current = latest.get(role)
        if current is None or opinion.revision_number > current.revision_number:
            latest[role] = opinion
    return latest


def opinions_are_aligned(
    drh_opinion: DecisionOpinion | None,
    manager_opinion: DecisionOpinion | None,
) -> bool:
    """Vérifie si DRH et Manager sont alignés sur une décision clôturable."""
    if drh_opinion is None or manager_opinion is None:
        return False
    if drh_opinion.avis != manager_opinion.avis:
        return False
    if drh_opinion.avis == OpinionType.COMPLEMENT_DEMANDE.value:
        return False
    return set(drh_opinion.candidature_ids) == set(manager_opinion.candidature_ids)


def _to_opinion_read(opinion: DecisionOpinion) -> DecisionOpinionRead:
    opinion_id = _require_id(opinion.id, "decision_opinion")
    return DecisionOpinionRead(
        id=opinion_id,
        decision_id=opinion.decision_id,
        role=OpinionRole(opinion.role),
        actor_id=opinion.actor_id,
        revision_number=opinion.revision_number,
        avis=OpinionType(opinion.avis),
        candidature_ids=list(opinion.candidature_ids),
        motif=opinion.motif,
        created_at=opinion.created_at,
    )


def _to_decision_read(decision: Decision, opinions: Sequence[DecisionOpinion]) -> DecisionRead:
    decision_id = _require_id(decision.id, "decision")
    latest = _latest_opinions_by_role(opinions)
    aligned = opinions_are_aligned(latest.get(OpinionRole.DRH), latest.get(OpinionRole.MANAGER))
    is_closed = DecisionStatus(decision.statut) in TERMINAL_DECISION_STATUSES
    return DecisionRead(
        id=decision_id,
        offre_id=decision.offre_id,
        statut=DecisionStatus(decision.statut),
        decision_mode=DecisionMode(decision.decision_mode) if decision.decision_mode else None,
        candidature_ids_retenues=list(decision.candidature_ids_retenues),
        motif_arbitrage=decision.motif_arbitrage,
        cloturee_par=decision.cloturee_par,
        cloturee_le=decision.cloturee_le,
        created_at=decision.created_at,
        aligned=aligned,
        closure_ready_double_validation=aligned and not is_closed,
        opinions=[_to_opinion_read(op) for op in opinions],
    )


def compute_synthese_read(
    offer: OfferSnapshot,
    evaluations: Sequence[EvaluationSnapshot],
    realized_interviews: Sequence[RealizedInterviewSnapshot],
    *,
    latest_synthese: Synthese | None = None,
) -> SyntheseRead:
    """Agrège les grilles soumises et détecte toute divergence de version (`v1` vs `v2`)."""
    submitted = [ev for ev in evaluations if ev.statut.upper() == "SOUMISE"]

    # Regroupement par version de grille pour alerte d'audit Samira / Inès.
    version_buckets: dict[int, tuple[int, set[int], set[int]]] = {}
    for ev in submitted:
        numero, cand_ids, eval_ids = version_buckets.get(
            ev.grille_version_id, (ev.grille_version_numero, set(), set())
        )
        cand_ids.add(ev.candidature_id)
        eval_ids.add(ev.evaluation_id)
        version_buckets[ev.grille_version_id] = (numero, cand_ids, eval_ids)

    versions_comparees = sorted(version_buckets.keys())
    version_mismatch_detected = len(versions_comparees) > 1
    version_mismatch_details = [
        VersionMismatchDetail(
            grille_version_id=version_id,
            grille_version_numero=version_buckets[version_id][0],
            candidature_ids=sorted(version_buckets[version_id][1]),
            evaluation_ids=sorted(version_buckets[version_id][2]),
        )
        for version_id in versions_comparees
    ]

    # Agrégation globale par critère.
    crit_meta: dict[int, tuple[str, str, float]] = {}
    crit_notes: dict[int, list[int]] = defaultdict(list)
    for ev in submitted:
        for note in ev.notes:
            crit_meta[note.critere_id] = (note.critere_libelle, note.categorie, float(note.poids))
            crit_notes[note.critere_id].append(note.note)

    criteres: list[CriterionSummary] = []
    for crit_id in sorted(crit_notes.keys()):
        scores = crit_notes[crit_id]
        libelle, categorie, poids = crit_meta[crit_id]
        note_min = min(scores)
        note_max = max(scores)
        ecart = note_max - note_min
        criteres.append(
            CriterionSummary(
                critere_id=crit_id,
                critere_libelle=libelle,
                categorie=categorie,
                poids=_round2(poids),
                nb_notes=len(scores),
                moyenne=_round2(sum(scores) / len(scores)),
                note_min=note_min,
                note_max=note_max,
                ecart=ecart,
                divergence_detectee=ecart >= SCORE_SPREAD_ALERT_THRESHOLD,
            )
        )

    # Agrégation par candidat.
    cand_evals: dict[int, list[EvaluationSnapshot]] = defaultdict(list)
    for ev in submitted:
        cand_evals[ev.candidature_id].append(ev)

    candidats: list[CandidateSummary] = []
    for cand_id in sorted(cand_evals.keys()):
        evs = cand_evals[cand_id]
        cand_crit_notes: dict[int, list[int]] = defaultdict(list)
        all_scores: list[int] = []
        recommandations: Counter[str] = Counter()
        for ev in evs:
            recommandations[ev.recommandation] += 1
            for note in ev.notes:
                crit_meta[note.critere_id] = (
                    note.critere_libelle,
                    note.categorie,
                    float(note.poids),
                )
                cand_crit_notes[note.critere_id].append(note.note)
                all_scores.append(note.note)

        cand_criteres: list[CandidateCriterionScore] = []
        weighted_sum = Decimal("0")
        weight_total = Decimal("0")
        for crit_id in sorted(cand_crit_notes.keys()):
            scores = cand_crit_notes[crit_id]
            libelle, categorie, poids = crit_meta[crit_id]
            avg = Decimal(str(sum(scores))) / Decimal(str(len(scores)))
            weight = Decimal(str(poids))
            weighted_sum += avg * weight
            weight_total += weight
            cand_criteres.append(
                CandidateCriterionScore(
                    critere_id=crit_id,
                    critere_libelle=libelle,
                    categorie=categorie,
                    poids=_round2(poids),
                    moyenne=_round2(avg),
                    note_min=min(scores),
                    note_max=max(scores),
                    ecart=max(scores) - min(scores),
                )
            )

        moyenne_globale = _round2(sum(all_scores) / len(all_scores)) if all_scores else None
        moyenne_ponderee = (
            _round2(weighted_sum / weight_total) if weight_total > Decimal("0") else None
        )

        candidats.append(
            CandidateSummary(
                candidature_id=cand_id,
                candidat_nom=evs[0].candidat_nom,
                grille_version_ids=sorted({ev.grille_version_id for ev in evs}),
                nb_evaluations=len(evs),
                moyenne_globale=moyenne_globale,
                moyenne_ponderee=moyenne_ponderee,
                recommandations=dict(sorted(recommandations.items())),
                criteres=cand_criteres,
            )
        )

    missing_grid_ids = sorted(
        interview.entretien_id
        for interview in realized_interviews
        if not interview.has_submitted_evaluation
    )

    return SyntheseRead(
        offre_id=offer.id,
        offre_titre=offer.titre,
        nb_postes=offer.nb_postes,
        offre_statut=offer.statut,
        synthese_id=latest_synthese.id if latest_synthese else None,
        transmise_le=latest_synthese.transmise_le if latest_synthese else None,
        preparee_par=latest_synthese.preparee_par if latest_synthese else None,
        version_mismatch_detected=version_mismatch_detected,
        versions_comparees=versions_comparees,
        version_mismatch_details=version_mismatch_details,
        nb_evaluations_soumises=len(submitted),
        entretiens_realises_total=len(realized_interviews),
        entretiens_sans_grille_ids=missing_grid_ids,
        pret_pour_transmission=len(missing_grid_ids) == 0,
        criteres=criteres,
        candidats=candidats,
    )


def _record_audit(
    session: Session,
    ports: DecisionPorts,
    *,
    offer: OfferSnapshot,
    entity_type: str,
    entity_id: int,
    action: str,
    actor: AuthenticatedActor,
    old_status: str | None,
    new_status: str | None,
    decision_mode: str | None = None,
    motif: str | None = None,
    metadata_json: dict[str, Any] | None = None,
) -> None:
    ports.audit.record(
        session,
        AuditEntryPayload(
            demande_id=offer.demande_id,
            offre_id=offer.id,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            actor_id=actor.user_id,
            actor_role=actor.role,
            old_status=old_status,
            new_status=new_status,
            decision_mode=decision_mode,
            motif=motif,
            fiche_version_id=None,
            via_ia=False,
            metadata_json=metadata_json or {},
        ),
    )


def get_synthese(
    session: Session,
    ports: DecisionPorts,
    actor: AuthenticatedActor,
    offre_id: int,
) -> SyntheseRead:
    _require_role(actor, SYNTHESE_READ_ROLES)
    offer = _get_offer_or_404(session, ports, offre_id)
    evaluations = ports.evaluations.list_submitted_evaluations(session, offre_id)
    realized = ports.evaluations.list_realized_interviews(session, offre_id)
    latest = _get_latest_synthese(session, offre_id)
    return compute_synthese_read(offer, evaluations, realized, latest_synthese=latest)


def transmettre_synthese(
    session: Session,
    ports: DecisionPorts,
    actor: AuthenticatedActor,
    offre_id: int,
) -> SyntheseTransmettreResponse:
    """RG-25 : transmet la synthèse si tous les entretiens réalisés ont leur grille soumise."""
    _require_role(actor, frozenset({"recruteur"}))
    offer = _get_offer_or_404(session, ports, offre_id)
    if offer.statut in CLOSED_OFFER_STATUSES:
        raise DecisionConflictError(
            "Impossible de transmettre la synthèse d'une offre déjà clôturée ou refusée.",
            code="OFFRE_CLOSED",
        )

    evaluations = ports.evaluations.list_submitted_evaluations(session, offre_id)
    realized = ports.evaluations.list_realized_interviews(session, offre_id)
    synthese_data = compute_synthese_read(offer, evaluations, realized)

    if not synthese_data.pret_pour_transmission:
        missing = ", ".join(str(i) for i in synthese_data.entretiens_sans_grille_ids)
        raise DecisionConflictError(
            f"Grilles d'évaluation manquantes pour les entretiens réalisés : {missing}.",
            code="RG_25_GRILLES_MANQUANTES",
        )

    now = utcnow()
    old_offer_status = offer.statut

    try:
        decision = _get_decision_locked(session, offre_id)
        if decision is not None and DecisionStatus(decision.statut) in TERMINAL_DECISION_STATUSES:
            raise DecisionConflictError(
                "La décision finale de cette offre est déjà clôturée.",
                code="DECISION_ALREADY_CLOSED",
            )

        synthese = Synthese(
            offre_id=offre_id,
            contenu_json=synthese_data.model_dump(mode="json"),
            version_mismatch_detected=synthese_data.version_mismatch_detected,
            versions_comparees=synthese_data.versions_comparees,
            preparee_par=actor.user_id,
            transmise_le=now,
            created_at=now,
        )
        session.add(synthese)
        session.flush()
        synthese_id = _require_id(synthese.id, "synthese")

        if decision is None:
            decision = Decision(
                offre_id=offre_id,
                statut=DecisionStatus.EN_DECISION_FINALE.value,
                created_at=now,
            )
            session.add(decision)
            session.flush()
        else:
            decision.statut = DecisionStatus.EN_DECISION_FINALE.value
            session.add(decision)
            session.flush()
        decision_id = _require_id(decision.id, "decision")

        ports.offers.update_status(session, offre_id, DecisionStatus.EN_DECISION_FINALE.value)
        _record_audit(
            session,
            ports,
            offer=offer,
            entity_type="synthese",
            entity_id=synthese_id,
            action="synthese.transmettre",
            actor=actor,
            old_status=old_offer_status,
            new_status=DecisionStatus.EN_DECISION_FINALE.value,
            metadata_json={
                "synthese_id": synthese_id,
                "decision_id": decision_id,
                "version_mismatch_detected": synthese_data.version_mismatch_detected,
                "versions_comparees": synthese_data.versions_comparees,
                "nb_evaluations_soumises": synthese_data.nb_evaluations_soumises,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return SyntheseTransmettreResponse(
        synthese_id=synthese_id,
        decision_id=decision_id,
        offre_id=offre_id,
        offre_statut=DecisionStatus.EN_DECISION_FINALE.value,
        decision_statut=DecisionStatus(decision.statut),
        version_mismatch_detected=synthese.version_mismatch_detected,
        versions_comparees=list(synthese.versions_comparees),
        transmise_le=now,
    )


def get_decision(
    session: Session,
    ports: DecisionPorts,
    actor: AuthenticatedActor,
    offre_id: int,
) -> DecisionRead:
    _require_role(actor, DECISION_READ_ROLES)
    _get_offer_or_404(session, ports, offre_id)
    decision = session.exec(select(Decision).where(Decision.offre_id == offre_id)).first()
    if decision is None or decision.id is None:
        raise DecisionNotFoundError(
            f"Aucune décision initiée pour l'offre {offre_id}.",
            code="DECISION_NOT_FOUND",
        )
    opinions = _list_opinions(session, decision.id)
    return _to_decision_read(decision, opinions)


def soumettre_avis(
    session: Session,
    ports: DecisionPorts,
    actor: AuthenticatedActor,
    offre_id: int,
    payload: AvisDecisionCreate,
) -> DecisionRead:
    """Enregistre un avis (append-only) et détecte automatiquement tout désaccord."""
    _require_role(actor, OPINION_ALLOWED_ROLES)
    offer = _get_offer_or_404(session, ports, offre_id)
    role = OpinionRole(actor.role)

    candidature_ids = _validate_unique_candidate_ids(
        payload.candidature_ids, field="candidature_ids"
    )
    candidates = ports.offers.list_candidates(session, offre_id)
    valid_candidate_ids = {c.id for c in candidates}
    unknown_ids = sorted(set(candidature_ids) - valid_candidate_ids)
    if unknown_ids:
        raise DecisionValidationError(
            f"Candidatures hors périmètre de l'offre {offre_id} : {unknown_ids}.",
            code="CANDIDATURE_NOT_IN_OFFRE",
            field="candidature_ids",
        )

    if payload.avis == OpinionType.RETENIR:
        if not candidature_ids:
            raise DecisionValidationError(
                "Sélectionnez au moins un candidat pour l'avis RETENIR.",
                code="CANDIDATURES_REQUIRED",
                field="candidature_ids",
            )
        if len(candidature_ids) > offer.nb_postes:
            raise DecisionValidationError(
                f"Impossible de retenir plus de {offer.nb_postes} candidat(s) (RG-26).",
                code="RG_26_NB_POSTES_DEPASSE",
                field="candidature_ids",
            )
    elif payload.avis == OpinionType.NE_RETENIR_PERSONNE and candidature_ids:
        raise DecisionValidationError(
            "Aucun candidat ne doit être sélectionné pour l'avis NE_RETENIR_PERSONNE.",
            code="CANDIDATURES_MUST_BE_EMPTY",
            field="candidature_ids",
        )

    try:
        decision = _get_decision_locked(session, offre_id)
        if decision is None or decision.id is None:
            raise DecisionConflictError(
                "La synthèse doit être transmise avant de soumettre un avis.",
                code="DECISION_NOT_INITIATED",
            )
        old_status = decision.statut
        if DecisionStatus(old_status) in TERMINAL_DECISION_STATUSES:
            raise DecisionConflictError(
                "La décision finale est déjà clôturée.",
                code="DECISION_ALREADY_CLOSED",
            )

        existing_opinions = _list_opinions(session, decision.id)
        latest = _latest_opinions_by_role(existing_opinions)
        previous_for_role = latest.get(role)
        other_role = OpinionRole.MANAGER if role == OpinionRole.DRH else OpinionRole.DRH
        other_latest = latest.get(other_role)

        is_revision = previous_for_role is not None
        revision_number = 1 if previous_for_role is None else previous_for_role.revision_number + 1

        diverges_from_other = other_latest is not None and (
            other_latest.avis != payload.avis.value
            or set(other_latest.candidature_ids) != set(candidature_ids)
        )
        motif_required = (
            is_revision
            or payload.avis in {OpinionType.NE_RETENIR_PERSONNE, OpinionType.COMPLEMENT_DEMANDE}
            or diverges_from_other
        )
        cleaned_motif = payload.motif.strip() if payload.motif else None
        if motif_required:
            cleaned_motif = _require_non_blank(
                cleaned_motif,
                message=(
                    "Un motif est obligatoire pour une révision d'avis, un refus, "
                    "une demande de complément ou un désaccord."
                ),
                code="MOTIF_REQUIRED",
                field="motif",
            )

        opinion = DecisionOpinion(
            decision_id=decision.id,
            role=role.value,
            actor_id=actor.user_id,
            revision_number=revision_number,
            avis=payload.avis.value,
            candidature_ids=candidature_ids,
            motif=cleaned_motif,
            created_at=utcnow(),
        )
        session.add(opinion)
        session.flush()
        opinion_id = _require_id(opinion.id, "decision_opinion")

        latest[role] = opinion
        drh_latest = latest.get(OpinionRole.DRH)
        manager_latest = latest.get(OpinionRole.MANAGER)
        if drh_latest is not None and manager_latest is not None:
            new_status = (
                DecisionStatus.EN_DECISION_FINALE
                if opinions_are_aligned(drh_latest, manager_latest)
                else DecisionStatus.DESACCORD_A_ARBITRER
            )
            decision.statut = new_status.value
            session.add(decision)
            session.flush()
        else:
            new_status = DecisionStatus(old_status)

        all_opinions = [*existing_opinions, opinion]
        _record_audit(
            session,
            ports,
            offer=offer,
            entity_type="decision_opinion",
            entity_id=opinion_id,
            action="decision.avis_revise" if is_revision else "decision.avis_soumis",
            actor=actor,
            old_status=old_status,
            new_status=new_status.value,
            motif=cleaned_motif,
            metadata_json={
                "decision_id": decision.id,
                "opinion_id": opinion_id,
                "role": role.value,
                "revision_number": revision_number,
                "avis": payload.avis.value,
                "candidature_ids": candidature_ids,
                "is_revision": is_revision,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return _to_decision_read(decision, all_opinions)


def cloturer_decision(
    session: Session,
    ports: DecisionPorts,
    actor: AuthenticatedActor,
    offre_id: int,
    payload: ClotureDecisionRequest,
) -> ClotureDecisionResponse:
    """Clôture atomique (DOUBLE_VALIDATION / DRH_UNILATERAL_OVERRIDE) ou renvoi complément."""
    _require_role(actor, frozenset({"drh"}))
    offer = _get_offer_or_404(session, ports, offre_id)
    candidates = ports.offers.list_candidates(session, offre_id)
    valid_candidate_ids = {c.id for c in candidates}

    retained_ids = _validate_unique_candidate_ids(
        payload.candidature_ids_retenues, field="candidature_ids_retenues"
    )
    unknown_ids = sorted(set(retained_ids) - valid_candidate_ids)
    if unknown_ids:
        raise DecisionValidationError(
            f"Candidatures hors périmètre de l'offre {offre_id} : {unknown_ids}.",
            code="CANDIDATURE_NOT_IN_OFFRE",
            field="candidature_ids_retenues",
        )

    if payload.action == ClotureAction.CLOTURER_RETENUE:
        if not retained_ids:
            raise DecisionValidationError(
                "Au moins un candidat doit être retenu pour clôturer en CLOTUREE_RETENUE.",
                code="CANDIDATURES_REQUIRED",
                field="candidature_ids_retenues",
            )
        if len(retained_ids) > offer.nb_postes:
            raise DecisionValidationError(
                f"Impossible de retenir plus de {offer.nb_postes} candidat(s) (RG-26).",
                code="RG_26_NB_POSTES_DEPASSE",
                field="candidature_ids_retenues",
            )
    elif retained_ids:
        raise DecisionValidationError(
            "Aucun candidat ne doit être retenu pour cette action.",
            code="CANDIDATURES_MUST_BE_EMPTY",
            field="candidature_ids_retenues",
        )

    if payload.action == ClotureAction.DEMANDER_COMPLEMENT:
        if payload.decision_mode is not None:
            raise DecisionValidationError(
                "decision_mode doit être vide pour une demande de complément.",
                code="INVALID_DECISION_MODE",
                field="decision_mode",
            )
        motif = _require_non_blank(
            payload.motif_arbitrage,
            message="Un motif est obligatoire pour demander un complément d'évaluation.",
            code="MOTIF_REQUIRED",
            field="motif_arbitrage",
        )
        return _handle_complement(session, ports, actor, offer, motif)

    if payload.decision_mode is None:
        raise DecisionValidationError(
            "Le champ decision_mode est obligatoire pour clôturer la décision.",
            code="DECISION_MODE_REQUIRED",
            field="decision_mode",
        )

    motif_arbitrage = payload.motif_arbitrage.strip() if payload.motif_arbitrage else None
    if payload.decision_mode == DecisionMode.DRH_UNILATERAL_OVERRIDE:
        motif_arbitrage = _require_non_blank(
            motif_arbitrage,
            message="Le motif d'arbitrage est obligatoire pour une décision unilatérale DRH.",
            code="MOTIF_ARBITRAGE_REQUIRED",
            field="motif_arbitrage",
        )
    elif payload.action == ClotureAction.CLOTURER_SANS_SUITE:
        motif_arbitrage = _require_non_blank(
            motif_arbitrage,
            message="Un motif est obligatoire pour clôturer une offre sans suite.",
            code="MOTIF_REQUIRED",
            field="motif_arbitrage",
        )

    final_status = (
        DecisionStatus.CLOTUREE_RETENUE
        if payload.action == ClotureAction.CLOTURER_RETENUE
        else DecisionStatus.CLOTUREE_SANS_SUITE
    )
    now = utcnow()

    try:
        decision = _get_decision_locked(session, offre_id)
        if decision is None or decision.id is None:
            raise DecisionConflictError(
                "La synthèse doit être transmise avant de clôturer la décision.",
                code="DECISION_NOT_INITIATED",
            )
        old_status = decision.statut
        if DecisionStatus(old_status) in TERMINAL_DECISION_STATUSES:
            raise DecisionConflictError(
                "La décision finale est déjà clôturée.",
                code="DECISION_ALREADY_CLOSED",
            )

        existing_opinions = _list_opinions(session, decision.id)
        latest = _latest_opinions_by_role(existing_opinions)

        if payload.decision_mode == DecisionMode.DOUBLE_VALIDATION:
            drh_latest = latest.get(OpinionRole.DRH)
            manager_latest = latest.get(OpinionRole.MANAGER)
            if drh_latest is None or not opinions_are_aligned(drh_latest, manager_latest):
                raise DecisionConflictError(
                    "Double validation impossible : la DRH et le Manager doivent "
                    "avoir soumis le même avis aligné (RG-27 / RG-28).",
                    code="RG_27_DOUBLE_VALIDATION_REQUIRED",
                )
            expected_avis = (
                OpinionType.RETENIR
                if final_status == DecisionStatus.CLOTUREE_RETENUE
                else OpinionType.NE_RETENIR_PERSONNE
            )
            if drh_latest.avis != expected_avis.value or set(drh_latest.candidature_ids) != set(
                retained_ids
            ):
                raise DecisionConflictError(
                    "La clôture demandée ne correspond pas à la proposition validée "
                    "par la DRH et le Manager (RG-27).",
                    code="RG_27_PROPOSITION_MISMATCH",
                )

        retained_set = set(retained_ids)
        rejected_ids = [
            cand.id
            for cand in candidates
            if cand.id not in retained_set and cand.statut not in SKIP_REJECTION_CANDIDATE_STATUSES
        ]

        decision.statut = final_status.value
        decision.decision_mode = payload.decision_mode.value
        decision.candidature_ids_retenues = retained_ids
        decision.motif_arbitrage = motif_arbitrage
        decision.cloturee_par = actor.user_id
        decision.cloturee_le = now
        session.add(decision)
        session.flush()

        ports.offers.update_status(session, offre_id, final_status.value)
        ports.offers.update_candidate_statuses(session, offre_id, retained_ids, rejected_ids)
        revoked_count = ports.offers.revoke_evaluator_accesses(session, offre_id, now)

        notifications_sent = 0
        for cand in candidates:
            if cand.id in retained_set:
                statut_final = "RETENUE"
            elif cand.id in rejected_ids:
                statut_final = "NON_RETENUE"
            else:
                continue
            ports.notifications.notify_candidate_decision(
                session,
                DecisionNotificationPayload(
                    offre_id=offre_id,
                    offre_titre=offer.titre,
                    candidature_id=cand.id,
                    candidat_email=cand.email,
                    candidat_nom=cand.nom_complet,
                    statut_final=statut_final,
                    idempotency_key=f"decision:{decision.id}:candidature:{cand.id}:{statut_final}",
                ),
            )
            notifications_sent += 1

        action = (
            "decision.override_drh"
            if payload.decision_mode == DecisionMode.DRH_UNILATERAL_OVERRIDE
            else "decision.cloturer"
        )
        _record_audit(
            session,
            ports,
            offer=offer,
            entity_type="decision",
            entity_id=decision.id,
            action=action,
            actor=actor,
            old_status=old_status,
            new_status=final_status.value,
            decision_mode=payload.decision_mode.value,
            motif=motif_arbitrage,
            metadata_json={
                "decision_id": decision.id,
                "decision_mode": payload.decision_mode.value,
                "candidatures_retenues_ids": retained_ids,
                "candidatures_non_retenues_ids": rejected_ids,
                "acces_evaluateurs_revoques": revoked_count,
                "notifications_envoyees": notifications_sent,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return ClotureDecisionResponse(
        decision=_to_decision_read(decision, existing_opinions),
        offre_statut=final_status.value,
        candidatures_retenues_ids=retained_ids,
        candidatures_non_retenues_ids=rejected_ids,
        acces_evaluateurs_revoques=revoked_count,
        notifications_envoyees=notifications_sent,
    )


def _handle_complement(
    session: Session,
    ports: DecisionPorts,
    actor: AuthenticatedActor,
    offer: OfferSnapshot,
    motif: str,
) -> ClotureDecisionResponse:
    """Cas 2 : renvoie l'offre en `EN_EVALUATION` avec motif obligatoire et avis historisé."""
    now = utcnow()
    try:
        decision = _get_decision_locked(session, offer.id)
        if decision is None or decision.id is None:
            raise DecisionConflictError(
                "La synthèse doit être transmise avant de demander un complément.",
                code="DECISION_NOT_INITIATED",
            )
        old_status = decision.statut
        if DecisionStatus(old_status) in TERMINAL_DECISION_STATUSES:
            raise DecisionConflictError(
                "La décision finale est déjà clôturée.",
                code="DECISION_ALREADY_CLOSED",
            )

        existing_opinions = _list_opinions(session, decision.id)
        latest = _latest_opinions_by_role(existing_opinions)
        previous_drh = latest.get(OpinionRole.DRH)
        next_revision = 1 if previous_drh is None else previous_drh.revision_number + 1

        opinion = DecisionOpinion(
            decision_id=decision.id,
            role=OpinionRole.DRH.value,
            actor_id=actor.user_id,
            revision_number=next_revision,
            avis=OpinionType.COMPLEMENT_DEMANDE.value,
            candidature_ids=[],
            motif=motif,
            created_at=now,
        )
        session.add(opinion)
        session.flush()

        decision.statut = DecisionStatus.EN_DECISION_FINALE.value
        decision.motif_arbitrage = motif
        session.add(decision)
        session.flush()

        ports.offers.update_status(session, offer.id, "EN_EVALUATION")
        _record_audit(
            session,
            ports,
            offer=offer,
            entity_type="decision",
            entity_id=decision.id,
            action="decision.complement_demande",
            actor=actor,
            old_status=old_status,
            new_status="EN_EVALUATION",
            motif=motif,
            metadata_json={
                "decision_id": decision.id,
                "opinion_id": opinion.id,
                "revision_number": next_revision,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return ClotureDecisionResponse(
        decision=_to_decision_read(decision, [*existing_opinions, opinion]),
        offre_statut="EN_EVALUATION",
        candidatures_retenues_ids=[],
        candidatures_non_retenues_ids=[],
        acces_evaluateurs_revoques=0,
        notifications_envoyees=0,
    )
