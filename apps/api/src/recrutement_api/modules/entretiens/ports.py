"""Ports (DIP) du module entretiens : notifications email / Mailpit (BE-10)."""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class InterviewNotificationEvent:
    """Événement métier structuré émis vers le service de notifications / SMTP Mailpit.

    Sécurité : `candidate_token` est transmis au transport email pour composer le lien
    direct sécurisé, et ne doit JAMAIS être écrit dans les logs applicatifs.
    """

    event_type: str
    entretien_id: int
    candidature_id: int
    offre_id: int | None
    candidat_email: str | None = None
    evaluator_ids: tuple[int, ...] = ()
    organise_par: int | None = None
    old_debut: datetime | None = None
    old_fin: datetime | None = None
    new_debut: datetime | None = None
    new_fin: datetime | None = None
    motif: str | None = None
    candidate_token: str | None = field(default=None, repr=False)


class NotificationPort(Protocol):
    """Port d'émission des notifications d'entretien (branché sur Mailpit en BE-10)."""

    def send(self, event: InterviewNotificationEvent) -> None: ...


class LoggingNotificationPort:
    """Adaptateur par défaut journalisant les événements sans jamais exposer de secret/token."""

    def send(self, event: InterviewNotificationEvent) -> None:
        logger.info(
            "Notification entretien émise : type=%s entretien_id=%s candidature_id=%s "
            "evaluators=%s has_token=%s",
            event.event_type,
            event.entretien_id,
            event.candidature_id,
            event.evaluator_ids,
            event.candidate_token is not None,
        )


_DEFAULT_NOTIFICATION_PORT: NotificationPort = LoggingNotificationPort()


def set_default_notification_port(port: NotificationPort) -> None:
    """Enregistre l'adaptateur concret (SMTP / Mailpit — BE-09) sans import circulaire."""
    global _DEFAULT_NOTIFICATION_PORT
    _DEFAULT_NOTIFICATION_PORT = port


def get_notification_port() -> NotificationPort:
    """Dépendance FastAPI surchargeable dans les tests."""
    return _DEFAULT_NOTIFICATION_PORT
