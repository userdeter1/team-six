"""Schémas Pydantic du module notifications (BE-09 / issue #10)."""

from datetime import datetime

from pydantic import BaseModel

from recrutement_api.modules.notifications.models import (
    NotificationCanal,
    NotificationEventType,
    NotificationStatus,
)


class EmailSlotOption(BaseModel):
    """Plage horaire proposée dans un email de convocation ou de report (Option B)."""

    debut: datetime
    fin: datetime
    is_primary: bool = False


class NotificationRead(BaseModel):
    id: int
    user_id: int | None
    candidat_id: int | None
    recipient_email: str
    canal: NotificationCanal
    event_type: NotificationEventType
    subject: str
    body_html: str
    body_text: str
    status: NotificationStatus
    idempotency_key: str
    sent_at: datetime | None
    created_at: datetime


class NotificationListRead(BaseModel):
    items: list[NotificationRead]
    total: int
    limit: int
    offset: int
