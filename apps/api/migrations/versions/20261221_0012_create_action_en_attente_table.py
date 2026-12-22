"""Crée la table `action_en_attente` pour la confirmation humaine idempotente (AI-05).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "action_en_attente",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("thread_id", sa.String(length=64), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("tool_name", sa.String(length=128), nullable=False),
        sa.Column("parametres_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("effets_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "statut",
            sa.String(length=32),
            nullable=False,
            server_default="EN_ATTENTE",
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "statut IN ('EN_ATTENTE', 'CONFIRMEE', 'ANNULEE', 'EXPIREE')",
            name="ck_action_en_attente_statut",
        ),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_action_en_attente_thread_id", "action_en_attente", ["thread_id"], unique=False
    )
    op.create_index(
        "ix_action_en_attente_conversation_id",
        "action_en_attente",
        ["conversation_id"],
        unique=False,
    )
    op.create_index("ix_action_en_attente_user_id", "action_en_attente", ["user_id"], unique=False)
    op.create_index(
        "ix_action_en_attente_tool_name", "action_en_attente", ["tool_name"], unique=False
    )
    op.create_index("ix_action_en_attente_statut", "action_en_attente", ["statut"], unique=False)
    op.create_index(
        "ix_action_en_attente_expires_at", "action_en_attente", ["expires_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_action_en_attente_expires_at", table_name="action_en_attente")
    op.drop_index("ix_action_en_attente_statut", table_name="action_en_attente")
    op.drop_index("ix_action_en_attente_tool_name", table_name="action_en_attente")
    op.drop_index("ix_action_en_attente_user_id", table_name="action_en_attente")
    op.drop_index("ix_action_en_attente_conversation_id", table_name="action_en_attente")
    op.drop_index("ix_action_en_attente_thread_id", table_name="action_en_attente")
    op.drop_table("action_en_attente")
