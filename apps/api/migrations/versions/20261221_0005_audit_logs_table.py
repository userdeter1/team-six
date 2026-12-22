"""Crée la table immuable audit_logs (append-only, BE-02).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("demande_id", sa.BigInteger(), nullable=True),
        sa.Column("offre_id", sa.BigInteger(), nullable=True),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("actor_id", sa.BigInteger(), nullable=False),
        sa.Column("actor_role", sa.String(length=32), nullable=False),
        sa.Column("old_status", sa.String(length=64), nullable=True),
        sa.Column("new_status", sa.String(length=64), nullable=True),
        sa.Column("decision_mode", sa.String(length=32), nullable=True),
        sa.Column("motif", sa.Text(), nullable=True),
        sa.Column("fiche_version_id", sa.BigInteger(), nullable=True),
        sa.Column("via_ia", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("btrim(entity_type) <> ''", name="ck_audit_logs_entity_type_non_empty"),
        sa.CheckConstraint("btrim(action) <> ''", name="ck_audit_logs_action_non_empty"),
        sa.CheckConstraint("btrim(actor_role) <> ''", name="ck_audit_logs_actor_role_non_empty"),
        sa.CheckConstraint(
            "decision_mode IS NULL OR decision_mode IN "
            "('DOUBLE_VALIDATION', 'DRH_UNILATERAL_OVERRIDE')",
            name="ck_audit_logs_decision_mode",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_logs_demande_id", "audit_logs", ["demande_id"])
    op.create_index("ix_audit_logs_offre_id", "audit_logs", ["offre_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_actor_id", "audit_logs", ["actor_id"])
    op.create_index("ix_audit_logs_actor_role", "audit_logs", ["actor_role"])
    op.create_index("ix_audit_logs_via_ia", "audit_logs", ["via_ia"])
    op.create_index("ix_audit_logs_entity", "audit_logs", ["entity_type", "entity_id"])
    op.create_index("ix_audit_logs_created_at_id", "audit_logs", ["created_at", "id"])

    # Immutabilité stricte côté PostgreSQL : aucun UPDATE ou DELETE autorisé sur audit_logs.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only (opération % interdite)', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_immutable
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS prevent_audit_log_mutation()")

    op.drop_index("ix_audit_logs_created_at_id", table_name="audit_logs")
    op.drop_index("ix_audit_logs_entity", table_name="audit_logs")
    op.drop_index("ix_audit_logs_via_ia", table_name="audit_logs")
    op.drop_index("ix_audit_logs_actor_role", table_name="audit_logs")
    op.drop_index("ix_audit_logs_actor_id", table_name="audit_logs")
    op.drop_index("ix_audit_logs_action", table_name="audit_logs")
    op.drop_index("ix_audit_logs_offre_id", table_name="audit_logs")
    op.drop_index("ix_audit_logs_demande_id", table_name="audit_logs")
    op.drop_table("audit_logs")
