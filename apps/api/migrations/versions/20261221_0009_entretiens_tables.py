"""Crée les tables du module entretiens & disponibilités (BE-08 / issue #9).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    op.create_table(
        "availability_slots",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("debut", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fin", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "disponible",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("fin > debut", name="ck_availability_slots_range"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_availability_slots_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_availability_slots_user_id", "availability_slots", ["user_id"])
    op.create_index(
        "ix_availability_slots_user_debut_fin",
        "availability_slots",
        ["user_id", "debut", "fin"],
    )
    op.execute(
        """
        ALTER TABLE availability_slots
        ADD CONSTRAINT excl_availability_slots_no_overlap
        EXCLUDE USING gist (
            user_id WITH =,
            tstzrange(debut, fin, '[)') WITH &&
        )
        """
    )

    op.create_table(
        "entretiens",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("candidature_id", sa.BigInteger(), nullable=False),
        sa.Column("offre_id", sa.BigInteger(), nullable=True),
        sa.Column("offre_version_id", sa.BigInteger(), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("duree_minutes", sa.Integer(), nullable=False),
        sa.Column("modalite", sa.String(length=16), nullable=False),
        sa.Column("lieu_ou_lien", sa.Text(), nullable=False),
        sa.Column("debut", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fin", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "statut",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'PROPOSE'"),
        ),
        sa.Column("consignes_candidat", sa.Text(), nullable=True),
        sa.Column("commentaire_candidat", sa.Text(), nullable=True),
        sa.Column("organise_par", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "type IN ('rh', 'technique', 'manager', 'test', 'mise_en_situation')",
            name="ck_entretiens_type",
        ),
        sa.CheckConstraint(
            "duree_minutes > 0 AND duree_minutes <= 480",
            name="ck_entretiens_duree_minutes",
        ),
        sa.CheckConstraint(
            "modalite IN ('presentiel', 'visio')",
            name="ck_entretiens_modalite",
        ),
        sa.CheckConstraint(
            "btrim(lieu_ou_lien) <> ''",
            name="ck_entretiens_lieu_ou_lien_non_empty",
        ),
        sa.CheckConstraint("fin > debut", name="ck_entretiens_range"),
        sa.CheckConstraint(
            "statut IN ("
            "'PROPOSE', 'CONFIRME', 'REPORT_A_TRAITER', 'REPROGRAMME', 'REALISE', 'ANNULE'"
            ")",
            name="ck_entretiens_statut",
        ),
        sa.ForeignKeyConstraint(
            ["candidature_id"],
            ["candidatures.id"],
            name="fk_entretiens_candidature_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["offre_id"],
            ["offres.id"],
            name="fk_entretiens_offre_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organise_par"],
            ["users.id"],
            name="fk_entretiens_organise_par",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_entretiens_candidature_id", "entretiens", ["candidature_id"])
    op.create_index("ix_entretiens_offre_id", "entretiens", ["offre_id"])
    op.create_index("ix_entretiens_offre_version_id", "entretiens", ["offre_version_id"])
    op.create_index("ix_entretiens_statut", "entretiens", ["statut"])
    op.create_index("ix_entretiens_organise_par", "entretiens", ["organise_par"])
    op.create_index("ix_entretiens_offre_statut", "entretiens", ["offre_id", "statut"])
    op.create_index("ix_entretiens_debut_fin", "entretiens", ["debut", "fin"])
    op.create_index(
        "ix_entretiens_candidature_statut",
        "entretiens",
        ["candidature_id", "statut"],
    )

    op.create_table(
        "proposed_slots",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entretien_id", sa.BigInteger(), nullable=False),
        sa.Column("debut", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fin", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "statut",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'PROPOSE'"),
        ),
        sa.Column(
            "is_primary",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("fin > debut", name="ck_proposed_slots_range"),
        sa.CheckConstraint(
            "statut IN ('PROPOSE', 'ACCEPTE', 'REFUSE', 'EXPIRE')",
            name="ck_proposed_slots_statut",
        ),
        sa.ForeignKeyConstraint(
            ["entretien_id"],
            ["entretiens.id"],
            name="fk_proposed_slots_entretien_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_proposed_slots_entretien_id", "proposed_slots", ["entretien_id"])
    op.create_index(
        "ix_proposed_slots_entretien_statut",
        "proposed_slots",
        ["entretien_id", "statut"],
    )
    op.create_index(
        "uq_proposed_slots_one_primary_active",
        "proposed_slots",
        ["entretien_id"],
        unique=True,
        postgresql_where=sa.text("is_primary = true AND statut = 'PROPOSE'"),
    )

    op.create_table(
        "evaluation_assignments",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entretien_id", sa.BigInteger(), nullable=False),
        sa.Column("evaluator_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "critere_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "questions_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'ASSIGNEE'"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('ASSIGNEE', 'EN_COURS', 'SOUMISE', 'REVOQUEE')",
            name="ck_evaluation_assignments_status",
        ),
        sa.ForeignKeyConstraint(
            ["entretien_id"],
            ["entretiens.id"],
            name="fk_evaluation_assignments_entretien_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evaluator_id"],
            ["users.id"],
            name="fk_evaluation_assignments_evaluator_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_evaluation_assignments_entretien_id",
        "evaluation_assignments",
        ["entretien_id"],
    )
    op.create_index(
        "ix_evaluation_assignments_evaluator_id",
        "evaluation_assignments",
        ["evaluator_id"],
    )
    op.create_index(
        "ix_evaluation_assignments_evaluator_status",
        "evaluation_assignments",
        ["evaluator_id", "status"],
    )
    op.create_index(
        "uq_evaluation_assignments_active",
        "evaluation_assignments",
        ["entretien_id", "evaluator_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'REVOQUEE'"),
    )

    op.create_table(
        "candidate_slot_tokens",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entretien_id", sa.BigInteger(), nullable=False),
        sa.Column("candidat_id", sa.BigInteger(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "char_length(token_hash) = 64",
            name="ck_candidate_slot_tokens_hash_len",
        ),
        sa.ForeignKeyConstraint(
            ["entretien_id"],
            ["entretiens.id"],
            name="fk_candidate_slot_tokens_entretien_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidat_id"],
            ["candidats.id"],
            name="fk_candidate_slot_tokens_candidat_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_candidate_slot_tokens_token_hash"),
    )
    op.create_index(
        "ix_candidate_slot_tokens_entretien_id",
        "candidate_slot_tokens",
        ["entretien_id"],
    )
    op.create_index(
        "ix_candidate_slot_tokens_candidat_id",
        "candidate_slot_tokens",
        ["candidat_id"],
    )
    op.create_index(
        "ix_candidate_slot_tokens_expires_at",
        "candidate_slot_tokens",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_table("candidate_slot_tokens")
    op.drop_table("evaluation_assignments")
    op.drop_table("proposed_slots")
    op.drop_table("entretiens")
    op.drop_table("availability_slots")
    op.execute("DROP EXTENSION IF EXISTS btree_gist")
