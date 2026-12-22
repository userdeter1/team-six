"""Modèles SQLModel du module notifications Email seul (SMTP / Mailpit — BE-09 / issue #10).

Les clés étrangères vers `users` et `candidats` sont déclarées par nom de table
(zéro import de `models.py` inter-modules conformément à `CONTRIBUTING.md`).
"""

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


def _sql_in_list(enum_cls: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum_cls)


class NotificationCanal(StrEnum):
    EMAIL = "email"


class NotificationStatus(StrEnum):
    SENT = "SENT"
    FAILED = "FAILED"


class NotificationEventType(StrEnum):
    """Types d'événements email (les 5 templates CDC §3.3 + alertes associées)."""

    CONVOCATION_ENTRETIEN = "entretien.convocation"
    CONFIRMATION_CRENEAU = "entretien.confirmation"
    CHANGEMENT_PLAGE = "entretien.changement_plage"
    DESISTEMENT_URGENCE = "entretien.desistement_urgence"
    CHANGEMENT_ETAPE_DECISION = "candidature.changement_etape"
    REPORT_A_TRAITER = "entretien.report_a_traiter"
    ANNULATION_ENTRETIEN = "entretien.annulation"


class Notification(SQLModel, table=True):
    """Journal immuable & idempotent des emails envoyés via SMTP / Mailpit."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_notifications_idempotency_key"),
        CheckConstraint(
            f"canal IN ({_sql_in_list(NotificationCanal)})",
            name="ck_notifications_canal",
        ),
        CheckConstraint(
            f"event_type IN ({_sql_in_list(NotificationEventType)})",
            name="ck_notifications_event_type",
        ),
        CheckConstraint(
            f"status IN ({_sql_in_list(NotificationStatus)})",
            name="ck_notifications_status",
        ),
        CheckConstraint(
            "btrim(recipient_email) <> ''",
            name="ck_notifications_recipient_non_empty",
        ),
        CheckConstraint(
            "btrim(idempotency_key) <> ''",
            name="ck_notifications_idempotency_non_empty",
        ),
        CheckConstraint(
            "status <> 'SENT' OR sent_at IS NOT NULL",
            name="ck_notifications_sent_at_required",
        ),
        Index("ix_notifications_user_created", "user_id", "created_at"),
        Index("ix_notifications_candidat_created", "candidat_id", "created_at"),
        Index("ix_notifications_recipient_created", "recipient_email", "created_at"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    user_id: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    candidat_id: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("candidats.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    recipient_email: str = Field(
        sa_column=Column(String(320), nullable=False, index=True),
    )
    canal: str = Field(
        default=NotificationCanal.EMAIL.value,
        sa_column=Column(
            String(16),
            nullable=False,
            server_default=text(f"'{NotificationCanal.EMAIL.value}'"),
        ),
    )
    event_type: str = Field(
        sa_column=Column(String(64), nullable=False, index=True),
    )
    subject: str = Field(
        sa_column=Column(String(255), nullable=False),
    )
    body_html: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    body_text: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    status: str = Field(
        sa_column=Column(String(16), nullable=False, index=True),
    )
    idempotency_key: str = Field(
        sa_column=Column(String(160), nullable=False),
    )
    error_message: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    sent_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            index=True,
            server_default=func.now(),
        ),
    )
