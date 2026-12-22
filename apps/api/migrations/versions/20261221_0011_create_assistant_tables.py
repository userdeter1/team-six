"""Crée les tables du socle agentique (conversations, messages, ai_run_logs, ia_feedback).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("thread_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("user_role", sa.String(length=32), nullable=False),
        sa.Column("context_type", sa.String(length=64), nullable=True),
        sa.Column("context_id", sa.BigInteger(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_conversations_thread_id", "conversations", ["thread_id"], unique=True)
    op.create_index("ix_conversations_user_id", "conversations", ["user_id"], unique=False)
    op.create_index("ix_conversations_user_role", "conversations", ["user_role"], unique=False)
    op.create_index("ix_conversations_context_id", "conversations", ["context_id"], unique=False)

    op.create_table(
        "messages",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.Column("role_message", sa.String(length=16), nullable=False),
        sa.Column("assistant", sa.String(length=8), nullable=True),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("content_text", sa.Text(), nullable=False),
        sa.Column("content_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_messages_conversation_id", "messages", ["conversation_id"], unique=False)
    op.create_index("ix_messages_role_message", "messages", ["role_message"], unique=False)
    op.create_index("ix_messages_run_id", "messages", ["run_id"], unique=False)

    op.create_table(
        "ai_run_logs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("assistant", sa.String(length=8), nullable=False),
        sa.Column("node", sa.String(length=64), nullable=False),
        sa.Column("tool_name", sa.String(length=128), nullable=True),
        sa.Column("input_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("output_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("tokens_in", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_out", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="OK"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_run_logs_run_id", "ai_run_logs", ["run_id"], unique=False)
    op.create_index(
        "ix_ai_run_logs_conversation_id", "ai_run_logs", ["conversation_id"], unique=False
    )
    op.create_index("ix_ai_run_logs_user_id", "ai_run_logs", ["user_id"], unique=False)
    op.create_index("ix_ai_run_logs_assistant", "ai_run_logs", ["assistant"], unique=False)
    op.create_index("ix_ai_run_logs_status", "ai_run_logs", ["status"], unique=False)
    op.create_index("ix_ai_run_logs_created_at", "ai_run_logs", ["created_at"], unique=False)

    op.create_table(
        "ia_feedback",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=True),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("correction", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rating IN (-1, 1)", name="ck_ia_feedback_rating"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["message_id"], ["messages.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ia_feedback_conversation_id", "ia_feedback", ["conversation_id"], unique=False
    )
    op.create_index("ix_ia_feedback_message_id", "ia_feedback", ["message_id"], unique=False)
    op.create_index("ix_ia_feedback_run_id", "ia_feedback", ["run_id"], unique=False)
    op.create_index("ix_ia_feedback_user_id", "ia_feedback", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_ia_feedback_user_id", table_name="ia_feedback")
    op.drop_index("ix_ia_feedback_run_id", table_name="ia_feedback")
    op.drop_index("ix_ia_feedback_message_id", table_name="ia_feedback")
    op.drop_index("ix_ia_feedback_conversation_id", table_name="ia_feedback")
    op.drop_table("ia_feedback")

    op.drop_index("ix_ai_run_logs_created_at", table_name="ai_run_logs")
    op.drop_index("ix_ai_run_logs_status", table_name="ai_run_logs")
    op.drop_index("ix_ai_run_logs_assistant", table_name="ai_run_logs")
    op.drop_index("ix_ai_run_logs_user_id", table_name="ai_run_logs")
    op.drop_index("ix_ai_run_logs_conversation_id", table_name="ai_run_logs")
    op.drop_index("ix_ai_run_logs_run_id", table_name="ai_run_logs")
    op.drop_table("ai_run_logs")

    op.drop_index("ix_messages_run_id", table_name="messages")
    op.drop_index("ix_messages_role_message", table_name="messages")
    op.drop_index("ix_messages_conversation_id", table_name="messages")
    op.drop_table("messages")

    op.drop_index("ix_conversations_context_id", table_name="conversations")
    op.drop_index("ix_conversations_user_role", table_name="conversations")
    op.drop_index("ix_conversations_user_id", table_name="conversations")
    op.drop_index("ix_conversations_thread_id", table_name="conversations")
    op.drop_table("conversations")
