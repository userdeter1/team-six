"""Crée les tables syntheses, decisions et decision_opinions (append-only).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "syntheses",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("offre_id", sa.BigInteger(), nullable=False),
        sa.Column("contenu_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "version_mismatch_detected",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "versions_comparees",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("preparee_par", sa.BigInteger(), nullable=False),
        sa.Column("transmise_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_syntheses_offre_id", "syntheses", ["offre_id"])
    op.create_index("ix_syntheses_preparee_par", "syntheses", ["preparee_par"])
    op.create_index("ix_syntheses_transmise_le", "syntheses", ["transmise_le"])

    op.create_table(
        "decisions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("offre_id", sa.BigInteger(), nullable=False),
        sa.Column("statut", sa.String(length=32), nullable=False),
        sa.Column("decision_mode", sa.String(length=32), nullable=True),
        sa.Column(
            "candidature_ids_retenues",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("motif_arbitrage", sa.Text(), nullable=True),
        sa.Column("cloturee_par", sa.BigInteger(), nullable=True),
        sa.Column("cloturee_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "statut IN ('EN_DECISION_FINALE', 'DESACCORD_A_ARBITRER', "
            "'CLOTUREE_RETENUE', 'CLOTUREE_SANS_SUITE')",
            name="ck_decisions_statut",
        ),
        sa.CheckConstraint(
            "decision_mode IS NULL OR decision_mode IN "
            "('DOUBLE_VALIDATION', 'DRH_UNILATERAL_OVERRIDE')",
            name="ck_decisions_mode",
        ),
        sa.CheckConstraint(
            "decision_mode <> 'DRH_UNILATERAL_OVERRIDE' OR "
            "(motif_arbitrage IS NOT NULL AND btrim(motif_arbitrage) <> '')",
            name="ck_decisions_override_motif",
        ),
        sa.CheckConstraint(
            "statut NOT IN ('CLOTUREE_RETENUE', 'CLOTUREE_SANS_SUITE') OR "
            "(decision_mode IS NOT NULL AND cloturee_par IS NOT NULL AND cloturee_le IS NOT NULL)",
            name="ck_decisions_closure_fields",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_decisions_offre_id", "decisions", ["offre_id"], unique=True)
    op.create_index("ix_decisions_statut", "decisions", ["statut"])
    op.create_index("ix_decisions_cloturee_par", "decisions", ["cloturee_par"])

    op.create_table(
        "decision_opinions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("decision_id", sa.BigInteger(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("actor_id", sa.BigInteger(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("avis", sa.String(length=32), nullable=False),
        sa.Column(
            "candidature_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("motif", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("role IN ('drh', 'manager')", name="ck_decision_opinions_role"),
        sa.CheckConstraint("revision_number >= 1", name="ck_decision_opinions_revision_positive"),
        sa.CheckConstraint(
            "avis IN ('RETENIR', 'NE_RETENIR_PERSONNE', 'COMPLEMENT_DEMANDE')",
            name="ck_decision_opinions_avis",
        ),
        sa.ForeignKeyConstraint(["decision_id"], ["decisions.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "decision_id",
            "role",
            "revision_number",
            name="uq_decision_opinions_decision_role_revision",
        ),
    )
    op.create_index("ix_decision_opinions_decision_id", "decision_opinions", ["decision_id"])
    op.create_index("ix_decision_opinions_actor_id", "decision_opinions", ["actor_id"])

    # Immutabilité stricte côté base : aucune révision ne peut être modifiée ni supprimée.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_decision_opinion_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'decision_opinions is append-only (opération % interdite)', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_decision_opinions_immutable
        BEFORE UPDATE OR DELETE ON decision_opinions
        FOR EACH ROW EXECUTE FUNCTION prevent_decision_opinion_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_decision_opinions_immutable ON decision_opinions")
    op.execute("DROP FUNCTION IF EXISTS prevent_decision_opinion_mutation()")

    op.drop_index("ix_decision_opinions_actor_id", table_name="decision_opinions")
    op.drop_index("ix_decision_opinions_decision_id", table_name="decision_opinions")
    op.drop_table("decision_opinions")

    op.drop_index("ix_decisions_cloturee_par", table_name="decisions")
    op.drop_index("ix_decisions_statut", table_name="decisions")
    op.drop_index("ix_decisions_offre_id", table_name="decisions")
    op.drop_table("decisions")

    op.drop_index("ix_syntheses_transmise_le", table_name="syntheses")
    op.drop_index("ix_syntheses_preparee_par", table_name="syntheses")
    op.drop_index("ix_syntheses_offre_id", table_name="syntheses")
    op.drop_table("syntheses")
