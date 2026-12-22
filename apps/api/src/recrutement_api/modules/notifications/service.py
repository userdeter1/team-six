"""Logique métier du module notifications Email seul (SMTP / Mailpit — BE-09 / issue #10).

Garanties clés :
- Envoi réel via SMTP vers Mailpit (`SMTP_HOST` / `SMTP_PORT`) avec les 5 templates CDC §3.3.
- Journalisation persistée dans `notifications` (`SENT` / `FAILED`) avec idempotence stricte
  sur `idempotency_key` (aucun doublon d'email envoyé).
- Résilience : une erreur réseau/SMTP est capturée, journalisée en `FAILED` sans jamais
  exposer de jeton candidat ou secret dans les logs, et sans casser la transaction métier.
- Cloisonnement strict sur `GET /api/notifications/me` (l'utilisateur/candidat ne voit que
  ses propres emails reçus).
- Zéro import de `models.py` d'un autre module (cf. `CONTRIBUTING.md`).
"""

import logging
import smtplib
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.db import get_engine
from recrutement_api.modules.auth import AuthenticatedUser
from recrutement_api.modules.auth.service import list_active_users_by_ids
from recrutement_api.modules.candidatures import (
    get_candidat_id_by_user_id,
    get_candidature_interview_context,
)
from recrutement_api.modules.entretiens import (
    InterviewNotificationEvent,
    get_entretien_notification_details,
)
from recrutement_api.modules.notifications.errors import (
    NotificationForbiddenError,
    NotificationNotFoundError,
    NotificationValidationError,
)
from recrutement_api.modules.notifications.models import (
    Notification,
    NotificationCanal,
    NotificationEventType,
    NotificationStatus,
    utcnow,
)
from recrutement_api.modules.notifications.schemas import (
    EmailSlotOption,
    NotificationListRead,
    NotificationRead,
)
from recrutement_api.modules.notifications.templates import (
    RenderedEmail,
    render_changement_etape_decision,
    render_changement_plage,
    render_confirmation_creneau,
    render_convocation_entretien,
    render_desistement_urgence,
    render_report_a_traiter_interne,
    sanitize_header,
)
from recrutement_api.modules.notifications.transport import (
    EmailTransport,
    get_email_transport,
)
from recrutement_api.modules.offres import get_offre_notification_info

logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 100
_MAX_ERROR_LENGTH = 500


def _require_id(entity_id: int | None, label: str) -> int:
    if entity_id is None:
        raise RuntimeError(f"Identifiant manquant après persistance de '{label}'.")
    return entity_id


def _normalize_email(email: str) -> str:
    cleaned = sanitize_header(email, max_length=320).lower()
    if not cleaned or "@" not in cleaned:
        raise NotificationValidationError(
            "Adresse email destinataire invalide.",
            code="INVALID_RECIPIENT_EMAIL",
            field="recipient_email",
        )
    return cleaned


def _normalize_idempotency_key(key: str) -> str:
    cleaned = key.strip()
    if not cleaned:
        raise NotificationValidationError(
            "La clé d'idempotence ne peut pas être vide.",
            code="EMPTY_IDEMPOTENCY_KEY",
            field="idempotency_key",
        )
    return cleaned[:160]


def _to_notification_read(row: Notification) -> NotificationRead:
    return NotificationRead(
        id=_require_id(row.id, "notifications"),
        user_id=row.user_id,
        candidat_id=row.candidat_id,
        recipient_email=row.recipient_email,
        canal=NotificationCanal(row.canal),
        event_type=NotificationEventType(row.event_type),
        subject=row.subject,
        body_html=row.body_html,
        body_text=row.body_text,
        status=NotificationStatus(row.status),
        idempotency_key=row.idempotency_key,
        sent_at=row.sent_at,
        created_at=row.created_at,
    )


def build_candidate_interview_link(
    entretien_id: int,
    *,
    token: str | None = None,
    settings: Settings | None = None,
) -> str:
    """Construit l'URL sécurisée du portail candidat pour confirmer ou choisir une plage."""
    cfg = settings or get_settings()
    base = cfg.app_public_base_url.rstrip("/")
    path = f"{base}/candidat/entretiens/{entretien_id}"
    if token:
        return f"{path}?{urlencode({'token': token})}"
    return path


def build_candidate_portal_link(*, settings: Settings | None = None) -> str:
    """Construit l'URL du tableau de bord multi-candidatures côté portail candidat."""
    cfg = settings or get_settings()
    return f"{cfg.app_public_base_url.rstrip('/')}/candidat/candidatures"


def send_email_notification(
    session: Session,
    *,
    recipient_email: str,
    event_type: NotificationEventType,
    rendered: RenderedEmail,
    idempotency_key: str,
    user_id: int | None = None,
    candidat_id: int | None = None,
    transport: EmailTransport | None = None,
) -> NotificationRead:
    """Envoie un email de manière idempotente et journalise `SENT` ou `FAILED` en base."""
    normalized_email = _normalize_email(recipient_email)
    normalized_key = _normalize_idempotency_key(idempotency_key)
    mailer = transport or get_email_transport()

    existing = session.exec(
        select(Notification).where(Notification.idempotency_key == normalized_key)
    ).first()
    if existing is not None and existing.status == NotificationStatus.SENT.value:
        return _to_notification_read(existing)

    send_error: str | None = None
    sent_at: datetime | None = None
    status_value = NotificationStatus.SENT.value
    try:
        mailer.send_email(
            recipient_email=normalized_email,
            subject=rendered.subject,
            body_text=rendered.body_text,
            body_html=rendered.body_html,
        )
        sent_at = utcnow()
    except (smtplib.SMTPException, OSError) as exc:
        status_value = NotificationStatus.FAILED.value
        send_error = f"{type(exc).__name__}: {exc}"[:_MAX_ERROR_LENGTH]
        logger.warning(
            "Échec d'envoi email SMTP : event_type=%s idempotency_key=%s error=%s",
            event_type.value,
            normalized_key,
            type(exc).__name__,
        )

    try:
        if existing is not None:
            existing.status = status_value
            existing.sent_at = sent_at
            existing.error_message = send_error
            existing.subject = rendered.subject
            existing.body_html = rendered.body_html
            existing.body_text = rendered.body_text
            session.add(existing)
            session.commit()
            session.refresh(existing)
            return _to_notification_read(existing)

        record = Notification(
            user_id=user_id,
            candidat_id=candidat_id,
            recipient_email=normalized_email,
            canal=NotificationCanal.EMAIL.value,
            event_type=event_type.value,
            subject=rendered.subject,
            body_html=rendered.body_html,
            body_text=rendered.body_text,
            status=status_value,
            idempotency_key=normalized_key,
            error_message=send_error,
            sent_at=sent_at,
            created_at=utcnow(),
        )
        session.add(record)
        session.commit()
        session.refresh(record)
        return _to_notification_read(record)
    except IntegrityError:
        session.rollback()
        concurrent = session.exec(
            select(Notification).where(Notification.idempotency_key == normalized_key)
        ).first()
        if concurrent is not None:
            return _to_notification_read(concurrent)
        raise


# ---------------------------------------------------------------------------
# Façades typées pour les 5 templates obligatoires (CDC §3.3)
# ---------------------------------------------------------------------------


def send_convocation_entretien_email(
    session: Session,
    *,
    recipient_email: str,
    recipient_name: str,
    offre_titre: str,
    type_entretien: str,
    duree_minutes: int,
    modalite: str,
    lieu_ou_lien: str,
    debut: datetime,
    fin: datetime,
    idempotency_key: str,
    consignes_preparation: str | None = None,
    proposed_slots: Sequence[EmailSlotOption] = (),
    action_url: str | None = None,
    is_evaluator_copy: bool = False,
    user_id: int | None = None,
    candidat_id: int | None = None,
    transport: EmailTransport | None = None,
) -> NotificationRead:
    rendered = render_convocation_entretien(
        recipient_name=recipient_name,
        offre_titre=offre_titre,
        type_entretien=type_entretien,
        duree_minutes=duree_minutes,
        modalite=modalite,
        lieu_ou_lien=lieu_ou_lien,
        debut=debut,
        fin=fin,
        consignes_preparation=consignes_preparation,
        proposed_slots=proposed_slots,
        action_url=action_url,
        is_evaluator_copy=is_evaluator_copy,
    )
    return send_email_notification(
        session,
        recipient_email=recipient_email,
        event_type=NotificationEventType.CONVOCATION_ENTRETIEN,
        rendered=rendered,
        idempotency_key=idempotency_key,
        user_id=user_id,
        candidat_id=candidat_id,
        transport=transport,
    )


def send_confirmation_creneau_email(
    session: Session,
    *,
    recipient_email: str,
    recipient_name: str,
    offre_titre: str,
    type_entretien: str,
    duree_minutes: int,
    modalite: str,
    lieu_ou_lien: str,
    debut: datetime,
    fin: datetime,
    idempotency_key: str,
    consignes_preparation: str | None = None,
    user_id: int | None = None,
    candidat_id: int | None = None,
    transport: EmailTransport | None = None,
) -> NotificationRead:
    rendered = render_confirmation_creneau(
        recipient_name=recipient_name,
        offre_titre=offre_titre,
        type_entretien=type_entretien,
        duree_minutes=duree_minutes,
        modalite=modalite,
        lieu_ou_lien=lieu_ou_lien,
        debut=debut,
        fin=fin,
        consignes_preparation=consignes_preparation,
    )
    return send_email_notification(
        session,
        recipient_email=recipient_email,
        event_type=NotificationEventType.CONFIRMATION_CRENEAU,
        rendered=rendered,
        idempotency_key=idempotency_key,
        user_id=user_id,
        candidat_id=candidat_id,
        transport=transport,
    )


def send_changement_plage_email(
    session: Session,
    *,
    recipient_email: str,
    recipient_name: str,
    offre_titre: str,
    type_entretien: str,
    duree_minutes: int,
    modalite: str,
    lieu_ou_lien: str,
    old_debut: datetime,
    old_fin: datetime,
    new_debut: datetime,
    new_fin: datetime,
    idempotency_key: str,
    proposed_slots: Sequence[EmailSlotOption] = (),
    action_url: str | None = None,
    requires_confirmation: bool = False,
    user_id: int | None = None,
    candidat_id: int | None = None,
    transport: EmailTransport | None = None,
) -> NotificationRead:
    rendered = render_changement_plage(
        recipient_name=recipient_name,
        offre_titre=offre_titre,
        type_entretien=type_entretien,
        duree_minutes=duree_minutes,
        modalite=modalite,
        lieu_ou_lien=lieu_ou_lien,
        old_debut=old_debut,
        old_fin=old_fin,
        new_debut=new_debut,
        new_fin=new_fin,
        proposed_slots=proposed_slots,
        action_url=action_url,
        requires_confirmation=requires_confirmation,
    )
    return send_email_notification(
        session,
        recipient_email=recipient_email,
        event_type=NotificationEventType.CHANGEMENT_PLAGE,
        rendered=rendered,
        idempotency_key=idempotency_key,
        user_id=user_id,
        candidat_id=candidat_id,
        transport=transport,
    )


def send_desistement_urgence_email(
    session: Session,
    *,
    recipient_email: str,
    recipient_name: str,
    offre_titre: str,
    type_entretien: str,
    old_debut: datetime,
    old_fin: datetime,
    idempotency_key: str,
    proposed_slots: Sequence[EmailSlotOption] = (),
    action_url: str | None = None,
    is_cancelled_definitively: bool = False,
    user_id: int | None = None,
    candidat_id: int | None = None,
    transport: EmailTransport | None = None,
) -> NotificationRead:
    rendered = render_desistement_urgence(
        recipient_name=recipient_name,
        offre_titre=offre_titre,
        type_entretien=type_entretien,
        old_debut=old_debut,
        old_fin=old_fin,
        proposed_slots=proposed_slots,
        action_url=action_url,
        is_cancelled_definitively=is_cancelled_definitively,
    )
    event_type = (
        NotificationEventType.ANNULATION_ENTRETIEN
        if is_cancelled_definitively
        else NotificationEventType.DESISTEMENT_URGENCE
    )
    return send_email_notification(
        session,
        recipient_email=recipient_email,
        event_type=event_type,
        rendered=rendered,
        idempotency_key=idempotency_key,
        user_id=user_id,
        candidat_id=candidat_id,
        transport=transport,
    )


def send_changement_etape_decision_email(
    session: Session,
    *,
    recipient_email: str,
    recipient_name: str,
    offre_titre: str,
    nouveau_statut: str,
    idempotency_key: str,
    message_complementaire: str | None = None,
    portal_url: str | None = None,
    user_id: int | None = None,
    candidat_id: int | None = None,
    transport: EmailTransport | None = None,
    settings: Settings | None = None,
) -> NotificationRead:
    resolved_portal_url = portal_url or build_candidate_portal_link(settings=settings)
    rendered = render_changement_etape_decision(
        recipient_name=recipient_name,
        offre_titre=offre_titre,
        nouveau_statut=nouveau_statut,
        message_complementaire=message_complementaire,
        portal_url=resolved_portal_url,
    )
    return send_email_notification(
        session,
        recipient_email=recipient_email,
        event_type=NotificationEventType.CHANGEMENT_ETAPE_DECISION,
        rendered=rendered,
        idempotency_key=idempotency_key,
        user_id=user_id,
        candidat_id=candidat_id,
        transport=transport,
    )


# ---------------------------------------------------------------------------
# Adaptateur `entretiens.ports.NotificationPort` -> SMTP / Mailpit
# ---------------------------------------------------------------------------


def _ts_tag(dt: datetime | None) -> str:
    return dt.isoformat() if dt is not None else "none"


def dispatch_interview_notification_event(
    session: Session,
    event: InterviewNotificationEvent,
    *,
    transport: EmailTransport | None = None,
    settings: Settings | None = None,
) -> list[NotificationRead]:
    """Traduit un `InterviewNotificationEvent` (BE-08) en emails SMTP + journalisation DB."""
    details = get_entretien_notification_details(session, event.entretien_id)
    if details is None:
        logger.warning(
            "Notification ignorée : entretien %s introuvable.",
            event.entretien_id,
        )
        return []

    cand_ctx = get_candidature_interview_context(session, event.candidature_id)
    candidat_email = (
        event.candidat_email
        if event.candidat_email
        else (cand_ctx.candidat_email if cand_ctx is not None else None)
    )
    candidat_name = (
        f"{cand_ctx.candidat_prenom} {cand_ctx.candidat_nom}".strip()
        if cand_ctx is not None
        else "Candidat"
    )
    candidat_id = cand_ctx.candidat_id if cand_ctx is not None else None
    candidat_user_id = cand_ctx.candidat_user_id if cand_ctx is not None else None

    resolved_offre_id = event.offre_id if event.offre_id is not None else details.offre_id
    offre_info = (
        get_offre_notification_info(session, resolved_offre_id)
        if resolved_offre_id is not None
        else None
    )
    offre_titre = (
        offre_info.titre
        if offre_info is not None
        else f"Offre #{resolved_offre_id or event.entretien_id}"
    )

    slot_options = [
        EmailSlotOption(debut=s.debut, fin=s.fin, is_primary=s.is_primary)
        for s in details.proposed_slots
    ]

    user_ids_to_lookup = sorted(
        {
            *event.evaluator_ids,
            *([event.organise_par] if event.organise_par is not None else []),
        }
    )
    users_by_id = {u.id: u for u in list_active_users_by_ids(session, user_ids_to_lookup)}

    sent: list[NotificationRead] = []
    ev_type = event.event_type

    if ev_type == "entretien.convocation":
        action_url = build_candidate_interview_link(
            event.entretien_id,
            token=event.candidate_token,
            settings=settings,
        )
        if candidat_email:
            sent.append(
                send_convocation_entretien_email(
                    session,
                    recipient_email=candidat_email,
                    recipient_name=candidat_name,
                    offre_titre=offre_titre,
                    type_entretien=details.type.value,
                    duree_minutes=details.duree_minutes,
                    modalite=details.modalite.value,
                    lieu_ou_lien=details.lieu_ou_lien,
                    debut=event.new_debut or details.debut,
                    fin=event.new_fin or details.fin,
                    consignes_preparation=details.consignes_candidat,
                    proposed_slots=slot_options,
                    action_url=action_url,
                    is_evaluator_copy=False,
                    user_id=candidat_user_id,
                    candidat_id=candidat_id,
                    idempotency_key=(
                        f"entretien:{event.entretien_id}:convocation:candidat:"
                        f"{_ts_tag(event.new_debut or details.debut)}"
                    ),
                    transport=transport,
                )
            )
        for eval_id in event.evaluator_ids:
            ev_user = users_by_id.get(eval_id)
            if ev_user is None:
                continue
            sent.append(
                send_convocation_entretien_email(
                    session,
                    recipient_email=ev_user.email,
                    recipient_name=f"{ev_user.prenom} {ev_user.nom}".strip(),
                    offre_titre=offre_titre,
                    type_entretien=details.type.value,
                    duree_minutes=details.duree_minutes,
                    modalite=details.modalite.value,
                    lieu_ou_lien=details.lieu_ou_lien,
                    debut=event.new_debut or details.debut,
                    fin=event.new_fin or details.fin,
                    consignes_preparation=details.consignes_candidat,
                    proposed_slots=slot_options,
                    action_url=None,
                    is_evaluator_copy=True,
                    user_id=ev_user.id,
                    candidat_id=None,
                    idempotency_key=(
                        f"entretien:{event.entretien_id}:convocation:eval:{ev_user.id}:"
                        f"{_ts_tag(event.new_debut or details.debut)}"
                    ),
                    transport=transport,
                )
            )

    elif ev_type == "entretien.confirmation":
        debut = event.new_debut or details.debut
        fin = event.new_fin or details.fin
        if candidat_email:
            sent.append(
                send_confirmation_creneau_email(
                    session,
                    recipient_email=candidat_email,
                    recipient_name=candidat_name,
                    offre_titre=offre_titre,
                    type_entretien=details.type.value,
                    duree_minutes=details.duree_minutes,
                    modalite=details.modalite.value,
                    lieu_ou_lien=details.lieu_ou_lien,
                    debut=debut,
                    fin=fin,
                    consignes_preparation=details.consignes_candidat,
                    user_id=candidat_user_id,
                    candidat_id=candidat_id,
                    idempotency_key=(
                        f"entretien:{event.entretien_id}:confirmation:candidat:{_ts_tag(debut)}"
                    ),
                    transport=transport,
                )
            )
        for eval_id in event.evaluator_ids:
            ev_user = users_by_id.get(eval_id)
            if ev_user is None:
                continue
            sent.append(
                send_confirmation_creneau_email(
                    session,
                    recipient_email=ev_user.email,
                    recipient_name=f"{ev_user.prenom} {ev_user.nom}".strip(),
                    offre_titre=offre_titre,
                    type_entretien=details.type.value,
                    duree_minutes=details.duree_minutes,
                    modalite=details.modalite.value,
                    lieu_ou_lien=details.lieu_ou_lien,
                    debut=debut,
                    fin=fin,
                    consignes_preparation=details.consignes_candidat,
                    user_id=ev_user.id,
                    candidat_id=None,
                    idempotency_key=(
                        f"entretien:{event.entretien_id}:confirmation:eval:{ev_user.id}:"
                        f"{_ts_tag(debut)}"
                    ),
                    transport=transport,
                )
            )

    elif ev_type in ("entretien.changement_plage", "entretien.reprogrammation"):
        is_reschedule = ev_type == "entretien.reprogrammation"
        old_debut = event.old_debut or details.debut
        old_fin = event.old_fin or details.fin
        new_debut = event.new_debut or details.debut
        new_fin = event.new_fin or details.fin
        reschedule_action_url: str | None = (
            build_candidate_interview_link(
                event.entretien_id,
                token=event.candidate_token,
                settings=settings,
            )
            if is_reschedule
            else None
        )
        if candidat_email:
            sent.append(
                send_changement_plage_email(
                    session,
                    recipient_email=candidat_email,
                    recipient_name=candidat_name,
                    offre_titre=offre_titre,
                    type_entretien=details.type.value,
                    duree_minutes=details.duree_minutes,
                    modalite=details.modalite.value,
                    lieu_ou_lien=details.lieu_ou_lien,
                    old_debut=old_debut,
                    old_fin=old_fin,
                    new_debut=new_debut,
                    new_fin=new_fin,
                    proposed_slots=slot_options if is_reschedule else (),
                    action_url=reschedule_action_url,
                    requires_confirmation=is_reschedule,
                    user_id=candidat_user_id,
                    candidat_id=candidat_id,
                    idempotency_key=(
                        f"entretien:{event.entretien_id}:{ev_type}:candidat:"
                        f"{_ts_tag(old_debut)}->{_ts_tag(new_debut)}"
                    ),
                    transport=transport,
                )
            )
        for eval_id in event.evaluator_ids:
            ev_user = users_by_id.get(eval_id)
            if ev_user is None:
                continue
            sent.append(
                send_changement_plage_email(
                    session,
                    recipient_email=ev_user.email,
                    recipient_name=f"{ev_user.prenom} {ev_user.nom}".strip(),
                    offre_titre=offre_titre,
                    type_entretien=details.type.value,
                    duree_minutes=details.duree_minutes,
                    modalite=details.modalite.value,
                    lieu_ou_lien=details.lieu_ou_lien,
                    old_debut=old_debut,
                    old_fin=old_fin,
                    new_debut=new_debut,
                    new_fin=new_fin,
                    proposed_slots=(),
                    action_url=None,
                    requires_confirmation=is_reschedule,
                    user_id=ev_user.id,
                    candidat_id=None,
                    idempotency_key=(
                        f"entretien:{event.entretien_id}:{ev_type}:eval:{ev_user.id}:"
                        f"{_ts_tag(old_debut)}->{_ts_tag(new_debut)}"
                    ),
                    transport=transport,
                )
            )

    elif ev_type in ("entretien.desistement_urgence", "entretien.annulation"):
        is_cancelled = ev_type == "entretien.annulation"
        old_debut = event.old_debut or details.debut
        old_fin = event.old_fin or details.fin
        if candidat_email:
            sent.append(
                send_desistement_urgence_email(
                    session,
                    recipient_email=candidat_email,
                    recipient_name=candidat_name,
                    offre_titre=offre_titre,
                    type_entretien=details.type.value,
                    old_debut=old_debut,
                    old_fin=old_fin,
                    proposed_slots=() if is_cancelled else slot_options,
                    action_url=None,
                    is_cancelled_definitively=is_cancelled,
                    user_id=candidat_user_id,
                    candidat_id=candidat_id,
                    idempotency_key=(
                        f"entretien:{event.entretien_id}:{ev_type}:candidat:{_ts_tag(old_debut)}"
                    ),
                    transport=transport,
                )
            )
        if event.organise_par is not None and not is_cancelled:
            org_user = users_by_id.get(event.organise_par)
            if org_user is not None:
                rendered_alert = render_report_a_traiter_interne(
                    recipient_name=f"{org_user.prenom} {org_user.nom}".strip(),
                    offre_titre=offre_titre,
                    candidat_nom=candidat_name,
                    old_debut=old_debut,
                    old_fin=old_fin,
                    raison=event.motif,
                )
                sent.append(
                    send_email_notification(
                        session,
                        recipient_email=org_user.email,
                        event_type=NotificationEventType.DESISTEMENT_URGENCE,
                        rendered=rendered_alert,
                        idempotency_key=(
                            f"entretien:{event.entretien_id}:{ev_type}:coord:{org_user.id}:"
                            f"{_ts_tag(old_debut)}"
                        ),
                        user_id=org_user.id,
                        candidat_id=None,
                        transport=transport,
                    )
                )

    elif ev_type == "entretien.report_a_traiter" and event.organise_par is not None:
        org_user = users_by_id.get(event.organise_par)
        if org_user is not None:
            old_debut = event.old_debut or details.debut
            old_fin = event.old_fin or details.fin
            rendered_alert = render_report_a_traiter_interne(
                recipient_name=f"{org_user.prenom} {org_user.nom}".strip(),
                offre_titre=offre_titre,
                candidat_nom=candidat_name,
                old_debut=old_debut,
                old_fin=old_fin,
                raison=event.motif,
            )
            sent.append(
                send_email_notification(
                    session,
                    recipient_email=org_user.email,
                    event_type=NotificationEventType.REPORT_A_TRAITER,
                    rendered=rendered_alert,
                    idempotency_key=(
                        f"entretien:{event.entretien_id}:report:coord:{org_user.id}:"
                        f"{_ts_tag(old_debut)}"
                    ),
                    user_id=org_user.id,
                    candidat_id=None,
                    transport=transport,
                )
            )

    return sent


class SmtpInterviewNotificationPort:
    """Implémentation concrète de `entretiens.ports.NotificationPort` branchée sur SMTP/Mailpit."""

    def __init__(
        self,
        *,
        transport: EmailTransport | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._transport = transport
        self._settings = settings

    def send(self, event: InterviewNotificationEvent) -> None:
        with Session(get_engine()) as session:
            dispatch_interview_notification_event(
                session,
                event,
                transport=self._transport,
                settings=self._settings,
            )


# ---------------------------------------------------------------------------
# Historique des emails reçus (`GET /api/notifications/me`)
# ---------------------------------------------------------------------------


def _build_owner_condition(session: Session, current_user: AuthenticatedUser) -> Any:
    candidat_id = get_candidat_id_by_user_id(session, current_user.id)
    normalized_email = current_user.email.strip().lower()
    clauses: list[Any] = [
        col(Notification.user_id) == current_user.id,
        func.lower(col(Notification.recipient_email)) == normalized_email,
    ]
    if candidat_id is not None:
        clauses.append(col(Notification.candidat_id) == candidat_id)
    return or_(*clauses)


def list_my_notifications(
    session: Session,
    current_user: AuthenticatedUser,
    *,
    event_type: NotificationEventType | None = None,
    status_filter: NotificationStatus | None = None,
    limit: int = 50,
    offset: int = 0,
) -> NotificationListRead:
    """Retourne l'historique paginé des emails reçus par l'utilisateur / candidat connecté."""
    bounded_limit = max(1, min(limit, MAX_PAGE_SIZE))
    bounded_offset = max(0, offset)

    conditions: list[Any] = [_build_owner_condition(session, current_user)]
    if event_type is not None:
        conditions.append(col(Notification.event_type) == event_type.value)
    if status_filter is not None:
        conditions.append(col(Notification.status) == status_filter.value)

    total = int(
        session.exec(select(func.count()).select_from(Notification).where(*conditions)).one()
    )
    if total == 0:
        return NotificationListRead(items=[], total=0, limit=bounded_limit, offset=bounded_offset)

    rows = list(
        session.exec(
            select(Notification)
            .where(*conditions)
            .order_by(col(Notification.created_at).desc(), col(Notification.id).desc())
            .offset(bounded_offset)
            .limit(bounded_limit)
        ).all()
    )
    return NotificationListRead(
        items=[_to_notification_read(row) for row in rows],
        total=total,
        limit=bounded_limit,
        offset=bounded_offset,
    )


def get_my_notification(
    session: Session,
    current_user: AuthenticatedUser,
    notification_id: int,
) -> NotificationRead:
    """Retourne le détail d'une notification si et seulement si elle appartient à l'utilisateur."""
    row = session.get(Notification, notification_id)
    if row is None:
        raise NotificationNotFoundError(f"Notification {notification_id} introuvable.")

    candidat_id = get_candidat_id_by_user_id(session, current_user.id)
    is_owner = (
        row.user_id == current_user.id
        or (candidat_id is not None and row.candidat_id == candidat_id)
        or row.recipient_email.strip().lower() == current_user.email.strip().lower()
    )
    if not is_owner:
        raise NotificationForbiddenError(
            "Accès interdit : cette notification ne vous est pas destinée."
        )
    return _to_notification_read(row)
