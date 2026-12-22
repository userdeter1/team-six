"""Ports (DIP) isolant `decisions` des modules externes pas encore fusionnés.

Aucun import de `models.py` d'un autre module n'est effectué (cf. CONTRIBUTING.md).
Dès le merge de BE-01 (#2), BE-02 (#3), BE-04 (#5) et BE-09 (#10), il suffit de
fournir les implémentations concrètes dans les dépendances FastAPI correspondantes.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

from sqlmodel import Session

from recrutement_api.modules.decisions.errors import DecisionDependencyNotConfiguredError


@dataclass(frozen=True, slots=True)
class AuthenticatedActor:
    """Identité vérifiée côté serveur (issues de BE-01 `get_current_user`)."""

    user_id: int
    role: str
    department_id: int | None = None
    email: str | None = None


@dataclass(frozen=True, slots=True)
class OfferSnapshot:
    id: int
    titre: str
    nb_postes: int
    statut: str
    demande_id: int | None = None
    manager_id: int | None = None
    recruteur_id: int | None = None


@dataclass(frozen=True, slots=True)
class CandidateSnapshot:
    id: int
    email: str
    nom_complet: str
    statut: str


@dataclass(frozen=True, slots=True)
class CriterionNoteSnapshot:
    critere_id: int
    critere_libelle: str
    poids: Decimal
    categorie: str
    note: int
    observation: str


@dataclass(frozen=True, slots=True)
class EvaluationSnapshot:
    evaluation_id: int
    entretien_id: int
    candidature_id: int
    candidat_nom: str
    evaluator_id: int
    grille_version_id: int
    grille_version_numero: int
    statut: str
    recommandation: str
    appreciation_generale: str
    notes: tuple[CriterionNoteSnapshot, ...]


@dataclass(frozen=True, slots=True)
class RealizedInterviewSnapshot:
    entretien_id: int
    candidature_id: int
    evaluateur_id: int
    has_submitted_evaluation: bool


@dataclass(frozen=True, slots=True)
class AuditEntryPayload:
    demande_id: int | None
    offre_id: int
    entity_type: str
    entity_id: int
    action: str
    actor_id: int
    actor_role: str
    old_status: str | None
    new_status: str | None
    decision_mode: str | None
    motif: str | None
    fiche_version_id: int | None
    via_ia: bool
    metadata_json: dict[str, Any]


@dataclass(frozen=True, slots=True)
class DecisionNotificationPayload:
    offre_id: int
    offre_titre: str
    candidature_id: int
    candidat_email: str
    candidat_nom: str
    statut_final: str
    idempotency_key: str


class OfferPort(Protocol):
    """Contrat vers `offres` (BE-04 #5) et `candidatures` (BE-06 #7 / BE-07 #8)."""

    def get_offer(self, session: Session, offre_id: int) -> OfferSnapshot | None: ...

    def update_status(self, session: Session, offre_id: int, new_status: str) -> None: ...

    def list_candidates(self, session: Session, offre_id: int) -> Sequence[CandidateSnapshot]: ...

    def update_candidate_statuses(
        self,
        session: Session,
        offre_id: int,
        retained_ids: Sequence[int],
        rejected_ids: Sequence[int],
    ) -> None: ...

    def revoke_evaluator_accesses(
        self,
        session: Session,
        offre_id: int,
        revoked_at: datetime,
    ) -> int: ...


class EvaluationsPort(Protocol):
    """Contrat vers `evaluations.service` (BE-09 #10) et `entretiens` (BE-08 #9)."""

    def list_submitted_evaluations(
        self, session: Session, offre_id: int
    ) -> Sequence[EvaluationSnapshot]: ...

    def list_realized_interviews(
        self, session: Session, offre_id: int
    ) -> Sequence[RealizedInterviewSnapshot]: ...


class AuditPort(Protocol):
    """Contrat vers `audit.service.record_audit_log` (BE-02 #3)."""

    def record(self, session: Session, entry: AuditEntryPayload) -> None: ...


class NotificationsPort(Protocol):
    """Contrat vers `notifications.service` (BE-09 #10)."""

    def notify_candidate_decision(
        self, session: Session, payload: DecisionNotificationPayload
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class DecisionPorts:
    """Regroupe les ports externes injectés dans le service."""

    offers: OfferPort
    evaluations: EvaluationsPort
    audit: AuditPort
    notifications: NotificationsPort


class UnconfiguredOfferPort:
    def get_offer(self, session: Session, offre_id: int) -> OfferSnapshot | None:
        raise DecisionDependencyNotConfiguredError("offres")

    def update_status(self, session: Session, offre_id: int, new_status: str) -> None:
        raise DecisionDependencyNotConfiguredError("offres")

    def list_candidates(self, session: Session, offre_id: int) -> Sequence[CandidateSnapshot]:
        raise DecisionDependencyNotConfiguredError("candidatures")

    def update_candidate_statuses(
        self,
        session: Session,
        offre_id: int,
        retained_ids: Sequence[int],
        rejected_ids: Sequence[int],
    ) -> None:
        raise DecisionDependencyNotConfiguredError("candidatures")

    def revoke_evaluator_accesses(
        self, session: Session, offre_id: int, revoked_at: datetime
    ) -> int:
        raise DecisionDependencyNotConfiguredError("documents.access_revocation")


class UnconfiguredEvaluationsPort:
    def list_submitted_evaluations(
        self, session: Session, offre_id: int
    ) -> Sequence[EvaluationSnapshot]:
        raise DecisionDependencyNotConfiguredError("evaluations")

    def list_realized_interviews(
        self, session: Session, offre_id: int
    ) -> Sequence[RealizedInterviewSnapshot]:
        raise DecisionDependencyNotConfiguredError("entretiens")


class UnconfiguredAuditPort:
    def record(self, session: Session, entry: AuditEntryPayload) -> None:
        raise DecisionDependencyNotConfiguredError("audit")


class UnconfiguredNotificationsPort:
    def notify_candidate_decision(
        self, session: Session, payload: DecisionNotificationPayload
    ) -> None:
        raise DecisionDependencyNotConfiguredError("notifications")


class ServiceOfferPort:
    """Adaptateur concret vers `offres`, `candidatures` et `entretiens` (zéro import ORM)."""

    def get_offer(self, session: Session, offre_id: int) -> OfferSnapshot | None:
        from recrutement_api.modules.offres import get_offre_for_decision

        snap = get_offre_for_decision(session, offre_id)
        if snap is None:
            return None
        return OfferSnapshot(
            id=snap.id,
            titre=snap.titre,
            nb_postes=snap.nb_postes,
            statut=snap.statut,
            demande_id=snap.demande_id,
            manager_id=snap.manager_id,
            recruteur_id=snap.recruteur_id,
        )

    def update_status(self, session: Session, offre_id: int, new_status: str) -> None:
        from recrutement_api.modules.offres import update_offre_status_for_decision

        update_offre_status_for_decision(session, offre_id, new_status)

    def list_candidates(self, session: Session, offre_id: int) -> Sequence[CandidateSnapshot]:
        from recrutement_api.modules.candidatures import list_candidates_for_decision

        return [
            CandidateSnapshot(
                id=item.id,
                email=item.email,
                nom_complet=item.nom_complet,
                statut=item.statut,
            )
            for item in list_candidates_for_decision(session, offre_id)
        ]

    def update_candidate_statuses(
        self,
        session: Session,
        offre_id: int,
        retained_ids: Sequence[int],
        rejected_ids: Sequence[int],
    ) -> None:
        from recrutement_api.modules.candidatures import update_candidature_statuses_from_decision

        update_candidature_statuses_from_decision(
            session,
            offre_id=offre_id,
            retained_ids=retained_ids,
            rejected_ids=rejected_ids,
        )

    def revoke_evaluator_accesses(
        self, session: Session, offre_id: int, revoked_at: datetime
    ) -> int:
        from recrutement_api.modules.entretiens import revoke_evaluator_assignments_for_offre

        _ = revoked_at
        return revoke_evaluator_assignments_for_offre(session, offre_id)


class ServiceEvaluationsPort:
    """Adaptateur concret vers `evaluations`, `entretiens` et `candidatures`."""

    def list_submitted_evaluations(
        self, session: Session, offre_id: int
    ) -> Sequence[EvaluationSnapshot]:
        from recrutement_api.modules.candidatures import list_candidates_for_decision
        from recrutement_api.modules.evaluations import list_submitted_evaluations_by_offre

        cand_names = {c.id: c.nom_complet for c in list_candidates_for_decision(session, offre_id)}
        submitted = list_submitted_evaluations_by_offre(session, offre_id)
        snapshots: list[EvaluationSnapshot] = []
        for ev in submitted:
            notes = tuple(
                CriterionNoteSnapshot(
                    critere_id=note.critere_id,
                    critere_libelle=note.critere_libelle or f"Critère #{note.critere_id}",
                    poids=note.poids if note.poids is not None else Decimal("0"),
                    categorie=note.categorie or "INDISPENSABLE",
                    note=note.note if note.note is not None else 0,
                    observation=note.observation,
                )
                for note in ev.notes
                if note.note is not None
            )
            snapshots.append(
                EvaluationSnapshot(
                    evaluation_id=ev.id,
                    entretien_id=ev.entretien_id,
                    candidature_id=ev.candidature_id,
                    candidat_nom=cand_names.get(
                        ev.candidature_id, f"Candidat #{ev.candidature_id}"
                    ),
                    evaluator_id=ev.evaluator_id,
                    grille_version_id=ev.grille_version_id,
                    grille_version_numero=ev.grille_version_numero or 1,
                    statut=ev.statut.value,
                    recommandation=ev.recommandation.value if ev.recommandation else "reserve",
                    appreciation_generale=ev.appreciation_generale or "",
                    notes=notes,
                )
            )
        return snapshots

    def list_realized_interviews(
        self, session: Session, offre_id: int
    ) -> Sequence[RealizedInterviewSnapshot]:
        from recrutement_api.modules.entretiens import (
            StatutEntretien,
            list_entretien_summaries_by_scope,
        )
        from recrutement_api.modules.evaluations import list_submitted_evaluations_by_offre

        submitted_pairs = {
            (ev.entretien_id, ev.evaluator_id)
            for ev in list_submitted_evaluations_by_offre(session, offre_id)
        }
        summaries = list_entretien_summaries_by_scope(session, offre_id=offre_id)
        result: list[RealizedInterviewSnapshot] = []
        for summary in summaries:
            if summary.statut != StatutEntretien.REALISE:
                continue
            for evaluator_id in summary.assigned_criteres_by_evaluator:
                result.append(
                    RealizedInterviewSnapshot(
                        entretien_id=summary.entretien_id,
                        candidature_id=summary.candidature_id,
                        evaluateur_id=evaluator_id,
                        has_submitted_evaluation=(summary.entretien_id, evaluator_id)
                        in submitted_pairs,
                    )
                )
        return result


class ServiceAuditPort:
    """Adaptateur concret vers `audit.service.record_audit_event`."""

    def record(self, session: Session, entry: AuditEntryPayload) -> None:
        from recrutement_api.modules.audit import AuditActor, record_audit_event

        record_audit_event(
            session,
            action=entry.action,
            entity_type=entry.entity_type,
            entity_id=entry.entity_id,
            actor=AuditActor(user_id=entry.actor_id, role=entry.actor_role),
            old_status=entry.old_status,
            new_status=entry.new_status,
            decision_mode=entry.decision_mode,
            motif=entry.motif,
            demande_id=entry.demande_id,
            offre_id=entry.offre_id,
            fiche_version_id=entry.fiche_version_id,
            via_ia=entry.via_ia,
            metadata=entry.metadata_json,
        )


class ServiceNotificationsPort:
    """Adaptateur concret vers `notifications` (session dédiée pour isoler les commits SMTP)."""

    def notify_candidate_decision(
        self, session: Session, payload: DecisionNotificationPayload
    ) -> None:
        from recrutement_api.core.db import get_engine
        from recrutement_api.modules.candidatures import get_candidature_interview_context
        from recrutement_api.modules.notifications import send_changement_etape_decision_email

        cand_ctx = get_candidature_interview_context(session, payload.candidature_id)
        with Session(get_engine()) as notif_session:
            send_changement_etape_decision_email(
                notif_session,
                recipient_email=payload.candidat_email,
                recipient_name=payload.candidat_nom,
                offre_titre=payload.offre_titre,
                nouveau_statut=payload.statut_final,
                idempotency_key=payload.idempotency_key,
                user_id=cand_ctx.candidat_user_id if cand_ctx is not None else None,
                candidat_id=cand_ctx.candidat_id if cand_ctx is not None else None,
            )


def get_default_ports() -> DecisionPorts:
    """Retourne les adaptateurs réels branchés sur les modules BE-01..BE-09."""
    return DecisionPorts(
        offers=ServiceOfferPort(),
        evaluations=ServiceEvaluationsPort(),
        audit=ServiceAuditPort(),
        notifications=ServiceNotificationsPort(),
    )
