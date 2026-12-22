"""Tables SQLModel du module assistant (conversations, messages, ai_run_logs, ia_feedback).

Découvertes automatiquement par Alembic via `recrutement_api.modules.import_models()`.
Aucun service externe (zéro LangSmith) : toutes les traces d'exécution sont persistées
localement dans PostgreSQL (`ai_run_logs`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, SmallInteger, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Conversation(SQLModel, table=True):
    """Fil conversationnel Chat-Centric associé à un `thread_id` LangGraph."""

    __tablename__ = "conversations"

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    thread_id: str = Field(max_length=64, unique=True, index=True)
    user_id: int = Field(sa_column=Column(BigInteger, nullable=False, index=True))
    user_role: str = Field(max_length=32, index=True)
    context_type: str | None = Field(default=None, max_length=64)
    context_id: int | None = Field(
        default=None, sa_column=Column(BigInteger, nullable=True, index=True)
    )
    title: str | None = Field(default=None, max_length=200)
    created_at: datetime = Field(
        default_factory=_utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=_utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class Message(SQLModel, table=True):
    """Message individuel d'une conversation (texte + blocs UI JSON)."""

    __tablename__ = "messages"

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    conversation_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    role_message: str = Field(max_length=16, index=True)  # user | assistant | tool
    assistant: str | None = Field(default=None, max_length=8)  # A0..A9
    run_id: str | None = Field(default=None, max_length=64, index=True)
    content_text: str = Field(sa_column=Column(Text, nullable=False))
    content_json: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
    )
    created_at: datetime = Field(
        default_factory=_utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class AiRunLog(SQLModel, table=True):
    """Trace locale d'exécution IA (remplace LangSmith — table `ai_run_logs` / `ia_trace`)."""

    __tablename__ = "ai_run_logs"

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    run_id: str = Field(max_length=64, index=True)
    conversation_id: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("conversations.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    user_id: int = Field(sa_column=Column(BigInteger, nullable=False, index=True))
    assistant: str = Field(max_length=8, index=True)  # A0..A9
    node: str = Field(max_length=64)
    tool_name: str | None = Field(default=None, max_length=128)
    input_summary: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
    )
    output_summary: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
    )
    tokens_in: int = Field(default=0)
    tokens_out: int = Field(default=0)
    duration_ms: int = Field(default=0)
    status: str = Field(default="OK", max_length=32, index=True)
    error_message: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    created_at: datetime = Field(
        default_factory=_utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )


class IaFeedback(SQLModel, table=True):
    """Retour utilisateur (👍 +1 / 👎 -1 + correction) sur une réponse de l'assistant."""

    __tablename__ = "ia_feedback"
    __table_args__ = (CheckConstraint("rating IN (-1, 1)", name="ck_ia_feedback_rating"),)

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    conversation_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    message_id: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("messages.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    run_id: str | None = Field(default=None, max_length=64, index=True)
    user_id: int = Field(sa_column=Column(BigInteger, nullable=False, index=True))
    rating: int = Field(sa_column=Column(SmallInteger, nullable=False))
    correction: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    created_at: datetime = Field(
        default_factory=_utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class ActionEnAttente(SQLModel, table=True):
    """Action IA (Type A) en attente de confirmation humaine (`interrupt()`).

    Garantit l'idempotence (usage unique) et l'expiration automatique après 15 minutes.
    """

    __tablename__ = "action_en_attente"
    __table_args__ = (
        CheckConstraint(
            "statut IN ('EN_ATTENTE', 'CONFIRMEE', 'ANNULEE', 'EXPIREE')",
            name="ck_action_en_attente_statut",
        ),
    )

    id: str = Field(max_length=64, primary_key=True)
    thread_id: str = Field(max_length=64, index=True)
    conversation_id: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("conversations.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    user_id: int = Field(sa_column=Column(BigInteger, nullable=False, index=True))
    tool_name: str = Field(max_length=128, index=True)
    parametres_json: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False),
    )
    effets_json: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False),
    )
    statut: str = Field(default="EN_ATTENTE", max_length=32, index=True)
    expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    executed_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=_utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
