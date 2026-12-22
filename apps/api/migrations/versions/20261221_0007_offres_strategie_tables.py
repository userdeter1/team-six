"""Crée les tables offres, offre_versions, cabinets et diffusion_strategies (BE-04).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "offres",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("demande_id", sa.BigInteger(), nullable=False),
        sa.Column("recruteur_id", sa.BigInteger(), nullable=False),
        sa.Column("fiche_version_id", sa.BigInteger(), nullable=False),
        sa.Column("statut", sa.String(length=32), nullable=False),
        sa.Column("version_courante", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "statut IN ("
            "'OFFRE_EN_PREPARATION', 'STRATEGIE_A_VALIDER', 'REVISION_STRATEGIE_DEMANDEE', "
            "'OUVERTE_PRESELECTION', 'EN_EVALUATION', 'EN_SYNTHESE', 'EN_DECISION_FINALE', "
            "'DESACCORD_A_ARBITRER', 'CLOTUREE_RETENUE', 'CLOTUREE_SANS_SUITE'"
            ")",
            name="ck_offres_statut",
        ),
        sa.CheckConstraint("version_courante >= 1", name="ck_offres_version_positive"),
        sa.ForeignKeyConstraint(["demande_id"], ["demandes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["fiche_version_id"], ["fiche_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["recruteur_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_offres_demande_id", "offres", ["demande_id"])
    op.create_index("ix_offres_recruteur_id", "offres", ["recruteur_id"])
    op.create_index("ix_offres_fiche_version_id", "offres", ["fiche_version_id"])
    op.create_index("ix_offres_statut", "offres", ["statut"])

    op.create_table(
        "offre_versions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("offre_id", sa.BigInteger(), nullable=False),
        sa.Column("numero", sa.Integer(), nullable=False),
        sa.Column("fiche_version_id", sa.BigInteger(), nullable=False),
        sa.Column("intitule", sa.Text(), nullable=False),
        sa.Column("missions", sa.Text(), nullable=False),
        sa.Column("lieu", sa.Text(), nullable=False),
        sa.Column("qualifications", sa.Text(), nullable=False),
        sa.Column("conditions", sa.Text(), nullable=False),
        sa.Column(
            "pieces_requises",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{cv}'::text[]"),
            nullable=False,
        ),
        sa.Column("motif_modification", sa.Text(), nullable=True),
        sa.Column("author_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("numero >= 1", name="ck_offre_versions_numero_positive"),
        sa.CheckConstraint(
            "numero = 1 OR (motif_modification IS NOT NULL AND btrim(motif_modification) <> '')",
            name="ck_offre_versions_motif_required",
        ),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["fiche_version_id"], ["fiche_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["offre_id"], ["offres.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("offre_id", "numero", name="uq_offre_versions_offre_numero"),
    )
    op.create_index("ix_offre_versions_offre_id", "offre_versions", ["offre_id"])
    op.create_index("ix_offre_versions_fiche_version_id", "offre_versions", ["fiche_version_id"])
    op.create_index("ix_offre_versions_author_id", "offre_versions", ["author_id"])

    op.create_table(
        "cabinets",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("nom", sa.Text(), nullable=False),
        sa.Column("wilaya", sa.String(length=120), nullable=True),
        sa.Column(
            "specialites",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("contact_email", sa.String(length=320), nullable=True),
        sa.Column("missions_realisees", sa.Integer(), server_default="0", nullable=False),
        sa.Column("taux_reussite", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.CheckConstraint("missions_realisees >= 0", name="ck_cabinets_missions_non_negative"),
        sa.CheckConstraint(
            "taux_reussite IS NULL OR (taux_reussite >= 0 AND taux_reussite <= 100)",
            name="ck_cabinets_taux_reussite_range",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_cabinets_nom", "cabinets", ["nom"])
    op.create_index("ix_cabinets_wilaya", "cabinets", ["wilaya"])
    op.create_index(
        "ix_cabinets_specialites_gin",
        "cabinets",
        ["specialites"],
        postgresql_using="gin",
    )

    op.create_table(
        "diffusion_strategies",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("offre_id", sa.BigInteger(), nullable=False),
        sa.Column("canaux", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("justification", sa.Text(), nullable=False),
        sa.Column("cabinet_id", sa.BigInteger(), nullable=True),
        sa.Column("cabinet_nom_ou_type", sa.Text(), nullable=True),
        sa.Column("motif_penurie", sa.Text(), nullable=True),
        sa.Column("delai_budget_indicatif", sa.Text(), nullable=True),
        sa.Column("statut", sa.String(length=32), nullable=False),
        sa.Column("motif_revision", sa.Text(), nullable=True),
        sa.Column("proposee_par", sa.BigInteger(), nullable=False),
        sa.Column("validee_par", sa.BigInteger(), nullable=True),
        sa.Column("validee_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "cardinality(canaux) >= 1", name="ck_diffusion_strategies_canaux_non_empty"
        ),
        sa.CheckConstraint(
            "canaux <@ ARRAY["
            "'DIFFUSION_INTERNE', 'PLATEFORME_EMPLOI', "
            "'RESEAUX_PROFESSIONNELS', 'CABINET_SPECIALISE'"
            "]::text[]",
            name="ck_diffusion_strategies_canaux_values",
        ),
        sa.CheckConstraint(
            "statut IN ('PROPOSEE', 'VALIDEE', 'REVISION_STRATEGIE_DEMANDEE')",
            name="ck_diffusion_strategies_statut",
        ),
        sa.CheckConstraint(
            "statut <> 'REVISION_STRATEGIE_DEMANDEE' OR "
            "(motif_revision IS NOT NULL AND btrim(motif_revision) <> '')",
            name="ck_diffusion_strategies_motif_revision_required",
        ),
        sa.CheckConstraint(
            "NOT ('CABINET_SPECIALISE' = ANY(canaux)) OR ("
            "(cabinet_id IS NOT NULL OR "
            "(cabinet_nom_ou_type IS NOT NULL AND btrim(cabinet_nom_ou_type) <> '')) "
            "AND motif_penurie IS NOT NULL AND btrim(motif_penurie) <> '' "
            "AND delai_budget_indicatif IS NOT NULL AND btrim(delai_budget_indicatif) <> ''"
            ")",
            name="ck_diffusion_strategies_cabinet_conditional",
        ),
        sa.ForeignKeyConstraint(["cabinet_id"], ["cabinets.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["offre_id"], ["offres.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["proposee_par"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["validee_par"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_diffusion_strategies_offre_id", "diffusion_strategies", ["offre_id"])
    op.create_index("ix_diffusion_strategies_cabinet_id", "diffusion_strategies", ["cabinet_id"])
    op.create_index("ix_diffusion_strategies_statut", "diffusion_strategies", ["statut"])
    op.create_index(
        "ix_diffusion_strategies_proposee_par", "diffusion_strategies", ["proposee_par"]
    )
    op.create_index("ix_diffusion_strategies_validee_par", "diffusion_strategies", ["validee_par"])
    op.create_index(
        "ix_diffusion_strategies_canaux_gin",
        "diffusion_strategies",
        ["canaux"],
        postgresql_using="gin",
    )

    # Immutabilité stricte des versions d'offre (RG-13 : v1 n'est jamais écrasée).
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_offre_version_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'offre_versions % est immuable (%)', OLD.id, TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_offre_versions_immutable
        BEFORE UPDATE OR DELETE ON offre_versions
        FOR EACH ROW EXECUTE FUNCTION prevent_offre_version_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_offre_versions_immutable ON offre_versions")
    op.execute("DROP FUNCTION IF EXISTS prevent_offre_version_mutation()")

    op.drop_index("ix_diffusion_strategies_canaux_gin", table_name="diffusion_strategies")
    op.drop_index("ix_diffusion_strategies_validee_par", table_name="diffusion_strategies")
    op.drop_index("ix_diffusion_strategies_proposee_par", table_name="diffusion_strategies")
    op.drop_index("ix_diffusion_strategies_statut", table_name="diffusion_strategies")
    op.drop_index("ix_diffusion_strategies_cabinet_id", table_name="diffusion_strategies")
    op.drop_index("ix_diffusion_strategies_offre_id", table_name="diffusion_strategies")
    op.drop_table("diffusion_strategies")

    op.drop_index("ix_cabinets_specialites_gin", table_name="cabinets")
    op.drop_index("ix_cabinets_wilaya", table_name="cabinets")
    op.drop_index("ix_cabinets_nom", table_name="cabinets")
    op.drop_table("cabinets")

    op.drop_index("ix_offre_versions_author_id", table_name="offre_versions")
    op.drop_index("ix_offre_versions_fiche_version_id", table_name="offre_versions")
    op.drop_index("ix_offre_versions_offre_id", table_name="offre_versions")
    op.drop_table("offre_versions")

    op.drop_index("ix_offres_statut", table_name="offres")
    op.drop_index("ix_offres_fiche_version_id", table_name="offres")
    op.drop_index("ix_offres_recruteur_id", table_name="offres")
    op.drop_index("ix_offres_demande_id", table_name="offres")
    op.drop_table("offres")
