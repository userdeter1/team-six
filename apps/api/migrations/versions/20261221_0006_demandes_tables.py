"""Crée les tables demandes, fiche_versions, demande_criteria et demande_precisions (BE-03).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "demandes",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("department_id", sa.BigInteger(), nullable=False),
        sa.Column("manager_id", sa.BigInteger(), nullable=False),
        sa.Column("statut", sa.String(length=32), nullable=False),
        sa.Column("version_courante", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "statut IN ('BROUILLON', 'EN_EXAMEN_DRH', 'PRECISION_DEMANDEE', "
            "'REFUSEE', 'OFFRE_EN_PREPARATION')",
            name="ck_demandes_statut",
        ),
        sa.CheckConstraint("version_courante >= 1", name="ck_demandes_version_positive"),
        sa.ForeignKeyConstraint(["department_id"], ["departments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["manager_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_demandes_department_id", "demandes", ["department_id"])
    op.create_index("ix_demandes_manager_id", "demandes", ["manager_id"])
    op.create_index("ix_demandes_statut", "demandes", ["statut"])

    op.create_table(
        "fiche_versions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("demande_id", sa.BigInteger(), nullable=False),
        sa.Column("numero", sa.Integer(), nullable=False),
        sa.Column("cause", sa.String(length=32), nullable=False),
        sa.Column("poste_remplace", sa.Text(), nullable=True),
        sa.Column("justification", sa.Text(), nullable=False),
        sa.Column("intitule", sa.Text(), nullable=False),
        sa.Column("missions", sa.Text(), nullable=False),
        sa.Column("responsabilites", sa.Text(), nullable=False),
        sa.Column("nb_postes", sa.SmallInteger(), nullable=False),
        sa.Column(
            "lieux_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("experience_min_mois", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column(
            "langues_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("date_souhaitee", sa.Date(), nullable=True),
        sa.Column("type_contrat", sa.String(length=64), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("author_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("numero >= 1", name="ck_fiche_versions_numero_positive"),
        sa.CheckConstraint(
            "cause IN ('depart', 'creation_poste', 'hausse_activite')",
            name="ck_fiche_versions_cause",
        ),
        sa.CheckConstraint(
            "cause <> 'depart' OR (poste_remplace IS NOT NULL AND btrim(poste_remplace) <> '')",
            name="ck_fiche_versions_depart_poste_remplace",
        ),
        sa.CheckConstraint("nb_postes > 0", name="ck_fiche_versions_nb_postes_positive"),
        sa.CheckConstraint("experience_min_mois >= 0", name="ck_fiche_versions_exp_non_negative"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["demande_id"], ["demandes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("demande_id", "numero", name="uq_fiche_versions_demande_numero"),
    )
    op.create_index("ix_fiche_versions_demande_id", "fiche_versions", ["demande_id"])
    op.create_index("ix_fiche_versions_author_id", "fiche_versions", ["author_id"])

    op.create_table(
        "demande_criteria",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("fiche_version_id", sa.BigInteger(), nullable=False),
        sa.Column("libelle", sa.Text(), nullable=False),
        sa.Column("competence_id", sa.BigInteger(), nullable=True),
        sa.Column("categorie", sa.String(length=32), nullable=False),
        sa.Column("rang", sa.SmallInteger(), nullable=False),
        sa.Column("poids", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("mode_verification", sa.String(length=32), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "categorie IN ('INDISPENSABLE', 'FORMABLE')",
            name="ck_demande_criteria_categorie",
        ),
        sa.CheckConstraint("rang >= 1", name="ck_demande_criteria_rang_positive"),
        sa.CheckConstraint("poids > 0 AND poids <= 100", name="ck_demande_criteria_poids_range"),
        sa.CheckConstraint(
            "mode_verification IN ('cv', 'entretien', 'test', 'mise_en_situation')",
            name="ck_demande_criteria_mode_verification",
        ),
        sa.ForeignKeyConstraint(["competence_id"], ["competences.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["fiche_version_id"], ["fiche_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fiche_version_id", "rang", name="uq_demande_criteria_version_rang"),
    )
    op.create_index(
        "ix_demande_criteria_fiche_version_id", "demande_criteria", ["fiche_version_id"]
    )
    op.create_index("ix_demande_criteria_competence_id", "demande_criteria", ["competence_id"])

    op.create_table(
        "demande_precisions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("demande_id", sa.BigInteger(), nullable=False),
        sa.Column("fiche_version_id", sa.BigInteger(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("champ_vise", sa.String(length=64), nullable=True),
        sa.Column("posee_par", sa.BigInteger(), nullable=False),
        sa.Column("reponse", sa.Text(), nullable=True),
        sa.Column("repondu_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["demande_id"], ["demandes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["fiche_version_id"], ["fiche_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["posee_par"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_demande_precisions_demande_id", "demande_precisions", ["demande_id"])
    op.create_index(
        "ix_demande_precisions_fiche_version_id", "demande_precisions", ["fiche_version_id"]
    )
    op.create_index("ix_demande_precisions_posee_par", "demande_precisions", ["posee_par"])

    # Immutabilité stricte côté PostgreSQL : toute version verrouillée (et ses critères) est figée.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_locked_fiche_version_mutation()
        RETURNS trigger AS $$
        BEGIN
            IF OLD.locked_at IS NOT NULL THEN
                RAISE EXCEPTION 'fiche_versions % est verrouillée et immuable (%)',
                    OLD.id, TG_OP;
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_fiche_versions_immutable
        BEFORE UPDATE OR DELETE ON fiche_versions
        FOR EACH ROW EXECUTE FUNCTION prevent_locked_fiche_version_mutation();
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_locked_criteria_mutation()
        RETURNS trigger AS $$
        DECLARE
            target_version_id bigint;
            is_locked boolean;
        BEGIN
            target_version_id := CASE WHEN TG_OP = 'INSERT' THEN NEW.fiche_version_id
                                      ELSE OLD.fiche_version_id END;
            SELECT (locked_at IS NOT NULL) INTO is_locked
            FROM fiche_versions WHERE id = target_version_id;
            IF COALESCE(is_locked, false) THEN
                RAISE EXCEPTION 'demande_criteria de la version verrouillée % est immuable (%)',
                    target_version_id, TG_OP;
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_demande_criteria_immutable
        BEFORE INSERT OR UPDATE OR DELETE ON demande_criteria
        FOR EACH ROW EXECUTE FUNCTION prevent_locked_criteria_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_demande_criteria_immutable ON demande_criteria")
    op.execute("DROP FUNCTION IF EXISTS prevent_locked_criteria_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_fiche_versions_immutable ON fiche_versions")
    op.execute("DROP FUNCTION IF EXISTS prevent_locked_fiche_version_mutation()")

    op.drop_index("ix_demande_precisions_posee_par", table_name="demande_precisions")
    op.drop_index("ix_demande_precisions_fiche_version_id", table_name="demande_precisions")
    op.drop_index("ix_demande_precisions_demande_id", table_name="demande_precisions")
    op.drop_table("demande_precisions")

    op.drop_index("ix_demande_criteria_competence_id", table_name="demande_criteria")
    op.drop_index("ix_demande_criteria_fiche_version_id", table_name="demande_criteria")
    op.drop_table("demande_criteria")

    op.drop_index("ix_fiche_versions_author_id", table_name="fiche_versions")
    op.drop_index("ix_fiche_versions_demande_id", table_name="fiche_versions")
    op.drop_table("fiche_versions")

    op.drop_index("ix_demandes_statut", table_name="demandes")
    op.drop_index("ix_demandes_manager_id", table_name="demandes")
    op.drop_index("ix_demandes_department_id", table_name="demandes")
    op.drop_table("demandes")
