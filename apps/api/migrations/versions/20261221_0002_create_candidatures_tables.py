"""Crée les tables du module candidatures (BE-06).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_MOTIFS: tuple[dict[str, str], ...] = (
    {
        "code": "EXP_INSUFF",
        "libelle": "Expérience insuffisante sur les critères indispensables",
        "applicable_a": "ecart",
    },
    {
        "code": "COMP_TECH_MANQ",
        "libelle": "Compétences techniques indispensables non démontrées",
        "applicable_a": "ecart",
    },
    {
        "code": "HORS_PERIMETRE",
        "libelle": "Profil hors périmètre du poste recherché",
        "applicable_a": "ecart",
    },
    {
        "code": "DOSSIER_INCOMPLET",
        "libelle": "Dossier de candidature incomplet après relance",
        "applicable_a": "ecart",
    },
    {
        "code": "BESOIN_NON_JUSTIFIE",
        "libelle": "Besoin de recrutement non justifié à ce stade",
        "applicable_a": "refus_demande",
    },
    {
        "code": "BUDGET_INDISPONIBLE",
        "libelle": "Budget non disponible pour l'exercice en cours",
        "applicable_a": "refus_demande",
    },
    {
        "code": "AUTRE_CANDIDAT_RETENU",
        "libelle": "Un autre candidat mieux aligné a été retenu",
        "applicable_a": "non_retenu",
    },
    {
        "code": "POSTE_SUSPENDU",
        "libelle": "Recrutement clôturé sans suite",
        "applicable_a": "non_retenu",
    },
)


def upgrade() -> None:
    op.create_table(
        "candidats",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("nom", sa.String(length=120), nullable=False),
        sa.Column("prenom", sa.String(length=120), nullable=False),
        sa.Column("telephone", sa.String(length=40), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_candidats_email", "candidats", ["email"], unique=True)
    op.create_index("ix_candidats_user_id", "candidats", ["user_id"], unique=False)

    motifs_table = op.create_table(
        "motifs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("libelle", sa.String(length=255), nullable=False),
        sa.Column("applicable_a", sa.String(length=32), nullable=False),
        sa.CheckConstraint(
            "applicable_a IN ('ecart', 'refus_demande', 'non_retenu')",
            name="ck_motifs_applicable_a",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_motifs_applicable_a", "motifs", ["applicable_a"], unique=False)
    op.create_index("ix_motifs_code", "motifs", ["code"], unique=True)

    op.create_table(
        "candidatures",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("candidat_id", sa.Integer(), nullable=False),
        sa.Column("offre_id", sa.Integer(), nullable=False),
        sa.Column("canal_source", sa.String(length=32), nullable=False),
        sa.Column(
            "statut",
            sa.String(length=32),
            server_default=sa.text("'RECUE'"),
            nullable=False,
        ),
        sa.Column(
            "pieces_manquantes",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column("score_indispensables", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("score_formables", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("score_total", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column(
            "recue_le",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "canal_source IN ('INTERNE', 'PLATEFORME', 'RESEAU_PRO', 'CABINET')",
            name="ck_candidatures_canal_source",
        ),
        sa.CheckConstraint(
            "statut IN ('RECUE', 'EN_ANALYSE', 'PRESELECTIONNEE', 'ECARTEE', "
            "'ENTRETIEN_PLANIFIE', 'REPORT_A_TRAITER', 'REPROGRAMME', 'EVALUEE', "
            "'EN_DECISION', 'RETENUE', 'NON_RETENUE')",
            name="ck_candidatures_statut",
        ),
        sa.ForeignKeyConstraint(["candidat_id"], ["candidats.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "candidat_id",
            "offre_id",
            name="uq_candidatures_candidat_offre",
        ),
    )
    op.create_index("ix_candidatures_candidat_id", "candidatures", ["candidat_id"], unique=False)
    op.create_index("ix_candidatures_offre_id", "candidatures", ["offre_id"], unique=False)
    op.create_index(
        "ix_candidatures_offre_statut",
        "candidatures",
        ["offre_id", "statut"],
        unique=False,
    )
    op.create_index(
        "ix_candidatures_offre_canal",
        "candidatures",
        ["offre_id", "canal_source"],
        unique=False,
    )
    op.create_index(
        "ix_candidatures_offre_score_total",
        "candidatures",
        ["offre_id", "score_total"],
        unique=False,
    )
    op.create_index(
        "ix_candidatures_offre_recue_le",
        "candidatures",
        ["offre_id", "recue_le"],
        unique=False,
    )

    op.create_table(
        "candidature_transitions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("candidature_id", sa.Integer(), nullable=False),
        sa.Column("de", sa.String(length=32), nullable=True),
        sa.Column("vers", sa.String(length=32), nullable=False),
        sa.Column("motif_id", sa.Integer(), nullable=True),
        sa.Column("commentaire", sa.Text(), nullable=True),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column("via_ia", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["candidature_id"], ["candidatures.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["motif_id"], ["motifs.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_candidature_transitions_actor_id",
        "candidature_transitions",
        ["actor_id"],
        unique=False,
    )
    op.create_index(
        "ix_candidature_transitions_candidature_id",
        "candidature_transitions",
        ["candidature_id"],
        unique=False,
    )
    op.create_index(
        "ix_candidature_transitions_created_at",
        "candidature_transitions",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_candidature_transitions_motif_id",
        "candidature_transitions",
        ["motif_id"],
        unique=False,
    )

    op.create_table(
        "avis_manager",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("candidature_id", sa.Integer(), nullable=False),
        sa.Column("demande_par", sa.Integer(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("avis", sa.String(length=32), nullable=True),
        sa.Column("commentaire", sa.Text(), nullable=True),
        sa.Column("repondu_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "avis IS NULL OR avis IN ('favorable', 'reserve', 'defavorable')",
            name="ck_avis_manager_avis",
        ),
        sa.ForeignKeyConstraint(["candidature_id"], ["candidatures.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_avis_manager_candidature_id",
        "avis_manager",
        ["candidature_id"],
        unique=False,
    )
    op.create_index("ix_avis_manager_demande_par", "avis_manager", ["demande_par"], unique=False)

    op.bulk_insert(motifs_table, list(DEFAULT_MOTIFS))


def downgrade() -> None:
    op.drop_index("ix_avis_manager_demande_par", table_name="avis_manager")
    op.drop_index("ix_avis_manager_candidature_id", table_name="avis_manager")
    op.drop_table("avis_manager")

    op.drop_index("ix_candidature_transitions_motif_id", table_name="candidature_transitions")
    op.drop_index("ix_candidature_transitions_created_at", table_name="candidature_transitions")
    op.drop_index(
        "ix_candidature_transitions_candidature_id",
        table_name="candidature_transitions",
    )
    op.drop_index("ix_candidature_transitions_actor_id", table_name="candidature_transitions")
    op.drop_table("candidature_transitions")

    op.drop_index("ix_candidatures_offre_recue_le", table_name="candidatures")
    op.drop_index("ix_candidatures_offre_score_total", table_name="candidatures")
    op.drop_index("ix_candidatures_offre_canal", table_name="candidatures")
    op.drop_index("ix_candidatures_offre_statut", table_name="candidatures")
    op.drop_index("ix_candidatures_offre_id", table_name="candidatures")
    op.drop_index("ix_candidatures_candidat_id", table_name="candidatures")
    op.drop_table("candidatures")

    op.drop_index("ix_motifs_code", table_name="motifs")
    op.drop_index("ix_motifs_applicable_a", table_name="motifs")
    op.drop_table("motifs")

    op.drop_index("ix_candidats_user_id", table_name="candidats")
    op.drop_index("ix_candidats_email", table_name="candidats")
    op.drop_table("candidats")
