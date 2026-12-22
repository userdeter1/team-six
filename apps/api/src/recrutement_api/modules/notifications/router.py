"""Routes HTTP du module notifications (Email seul SMTP / Mailpit — BE-09 / issue #10).

Expose :
- `GET /api/notifications/me` : historique paginé des emails reçus par l'utilisateur/candidat
- `GET /api/notifications/me/{notification_id}` : détail d'un email reçu (cloisonné)
"""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query

from recrutement_api.core.db import SessionDep
from recrutement_api.modules.auth import CurrentUserDep
from recrutement_api.modules.entretiens.ports import set_default_notification_port
from recrutement_api.modules.notifications import service
from recrutement_api.modules.notifications.errors import NotificationError
from recrutement_api.modules.notifications.models import (
    NotificationEventType,
    NotificationStatus,
)
from recrutement_api.modules.notifications.schemas import (
    NotificationListRead,
    NotificationRead,
)

# Branche automatiquement les événements BE-08 (`entretiens`) sur le transport SMTP / Mailpit.
set_default_notification_port(service.SmtpInterviewNotificationPort())

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _raise_http(exc: NotificationError) -> HTTPException:
    detail: dict[str, Any] = {
        "error": exc.message,
        "code": exc.code,
        "champ": exc.field,
    }
    if exc.details is not None:
        detail["details"] = exc.details
    return HTTPException(status_code=exc.status_code, detail=detail)


@router.get(
    "/me",
    response_model=NotificationListRead,
    summary="Historique paginé des emails reçus par le candidat ou utilisateur connecté",
)
def list_my_notifications(
    session: SessionDep,
    current_user: CurrentUserDep,
    event_type: Annotated[NotificationEventType | None, Query()] = None,
    status_filter: Annotated[NotificationStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=service.MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> NotificationListRead:
    try:
        return service.list_my_notifications(
            session,
            current_user,
            event_type=event_type,
            status_filter=status_filter,
            limit=limit,
            offset=offset,
        )
    except NotificationError as exc:
        raise _raise_http(exc) from exc


@router.get(
    "/me/{notification_id}",
    response_model=NotificationRead,
    summary="Détail d'un email reçu par l'utilisateur connecté",
)
def read_my_notification(
    notification_id: int,
    session: SessionDep,
    current_user: CurrentUserDep,
) -> NotificationRead:
    try:
        return service.get_my_notification(session, current_user, notification_id)
    except NotificationError as exc:
        raise _raise_http(exc) from exc
