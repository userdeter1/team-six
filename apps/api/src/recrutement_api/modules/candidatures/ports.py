"""Ports d'intégration découplés vers les modules auth, audit et offres.

Tant que BE-01 (#2), BE-02 (#3) et BE-04 (#5) ne sont pas fusionnés sur `main`,
le module `candidatures` dépend uniquement de ces contrats typés :
- `get_current_actor` échoue fermé (HTTP 401) par défaut, sans aucun contournement.
- `AuditPort` journalise proprement en log structuré jusqu'au branchement de `audit_logs`.
- `CriteriaProviderPort` expose la récupération des critères actifs d'une `fiche_version`.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

from sqlmodel import Session, select

from recrutement_api.core.db import SessionDep
from recrutement_api.modules.auth import CurrentUserDep, UserRole
from recrutement_api.modules.candidatures.models import Candidat, CategorieCritere

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ActorContext:
    """Identité minimale de l'utilisateur authentifié (alignée sur BE-01 #2)."""

    user_id: int
    role: str
    email: str | None = None
    candidat_id: int | None = None


@dataclass(frozen=True, slots=True)
class CriteriumDefinition:
    """Définition d'un critère pondéré issu de la `fiche_version` active."""

    id: str | int
    libelle: str
    categorie: CategorieCritere
    poids: Decimal


class AuditPort(Protocol):
    """Contrat minimal compatible avec `audit.service.record_audit_event` (BE-02 #3)."""

    def record_event(
        self,
        session: Session,
        *,
        action: str,
        entity_type: str,
        entity_id: int,
        actor: ActorContext,
        old_status: str | None = None,
        new_status: str | None = None,
        motif: str | None = None,
        demande_id: int | None = None,
        offre_id: int | None = None,
        fiche_version_id: int | None = None,
        via_ia: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> None: ...


class CriteriaProviderPort(Protocol):
    """Contrat de lecture des critères actifs d'une offre (BE-04 #5)."""

    def get_active_criteria(
        self,
        session: Session,
        offre_id: int,
    ) -> Sequence[CriteriumDefinition]: ...


class LoggingAuditAdapter:
    """Adaptateur transitoire tant que la table `audit_logs` (BE-02 #3) n'existe pas."""

    def record_event(
        self,
        session: Session,
        *,
        action: str,
        entity_type: str,
        entity_id: int,
        actor: ActorContext,
        old_status: str | None = None,
        new_status: str | None = None,
        motif: str | None = None,
        demande_id: int | None = None,
        offre_id: int | None = None,
        fiche_version_id: int | None = None,
        via_ia: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        logger.info(
            "audit_event action=%s entity=%s:%s actor=%s(%s) %s->%s offre_id=%s via_ia=%s motif=%s",
            action,
            entity_type,
            entity_id,
            actor.user_id,
            actor.role,
            old_status,
            new_status,
            offre_id,
            via_ia,
            motif,
            extra={"audit_metadata": dict(metadata) if metadata else {}},
        )


class EmptyCriteriaProvider:
    """Fournisseur par défaut tant que `offres` / `fiche_versions` ne sont pas fusionnés."""

    def get_active_criteria(
        self,
        session: Session,
        offre_id: int,
    ) -> Sequence[CriteriumDefinition]:
        return ()


class DatabaseAuditAdapter:
    """Adaptateur concret branché sur `audit.service.record_audit_event` (BE-02)."""

    def record_event(
        self,
        session: Session,
        *,
        action: str,
        entity_type: str,
        entity_id: int,
        actor: ActorContext,
        old_status: str | None = None,
        new_status: str | None = None,
        motif: str | None = None,
        demande_id: int | None = None,
        offre_id: int | None = None,
        fiche_version_id: int | None = None,
        via_ia: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        from recrutement_api.modules.audit import AuditActor, record_audit_event
        from recrutement_api.modules.offres import get_offre_audit_context

        resolved_demande_id = demande_id
        if resolved_demande_id is None and offre_id is not None:
            resolved_demande_id, _ = get_offre_audit_context(session, offre_id)

        record_audit_event(
            session,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor=AuditActor(user_id=actor.user_id, role=actor.role, email=actor.email),
            old_status=old_status,
            new_status=new_status,
            motif=motif,
            demande_id=resolved_demande_id,
            offre_id=offre_id,
            fiche_version_id=fiche_version_id,
            via_ia=via_ia,
            metadata=dict(metadata) if metadata else None,
        )


def get_current_actor(current_user: CurrentUserDep, session: SessionDep) -> ActorContext:
    """Résout le contexte acteur depuis le JWT vérifié (`auth.CurrentUserDep`)."""
    candidat_id: int | None = None
    if current_user.role == UserRole.CANDIDAT:
        row = session.exec(select(Candidat.id).where(Candidat.user_id == current_user.id)).first()
        if row is not None:
            candidat_id = int(row)
    return ActorContext(
        user_id=current_user.id,
        role=current_user.role.value,
        email=current_user.email,
        candidat_id=candidat_id,
    )


def get_audit_port() -> AuditPort:
    """Dépendance du port d'audit branchée sur `audit_logs`."""
    return DatabaseAuditAdapter()


def get_criteria_provider() -> CriteriaProviderPort:
    """Dépendance du fournisseur de critères (à remplacer par BE-04 #5)."""
    return EmptyCriteriaProvider()
