"""Crée les tables des modules evaluations & notifications (BE-09 / issue #10).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evaluations",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entretien_id", sa.BigInteger(), nullable=False),
        sa.Column("evaluator_id", sa.BigInteger(), nullable=False),
        sa.Column("grille_version_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "statut",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'BROUILLON'"),
        ),
        sa.Column("appreciation_generale", sa.Text(), nullable=True),
        sa.Column("recommandation", sa.String(length=16), nullable=True),
        sa.Column("soumise_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "statut IN ('BROUILLON', 'SOUMISE')",
            name="ck_evaluations_statut",
        ),
        sa.CheckConstraint(
            "recommandation IS NULL OR recommandation IN ('favorable', 'reserve', 'defavorable')",
            name="ck_evaluations_recommandation",
        ),
        sa.CheckConstraint(
            "statut <> 'SOUMISE' OR soumise_le IS NOT NULL",
            name="ck_evaluations_soumise_le_required",
        ),
        sa.ForeignKeyConstraint(
            ["entretien_id"],
            ["entretiens.id"],
            name="fk_evaluations_entretien_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evaluator_id"],
            ["users.id"],
            name="fk_evaluations_evaluator_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["grille_version_id"],
            ["fiche_versions.id"],
            name="fk_evaluations_grille_version_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "entretien_id",
            "evaluator_id",
            name="uq_evaluations_entretien_evaluator",
        ),
    )
    op.create_index("ix_evaluations_entretien_id", "evaluations", ["entretien_id"])
    op.create_index("ix_evaluations_evaluator_id", "evaluations", ["evaluator_id"])
    op.create_index("ix_evaluations_grille_version_id", "evaluations", ["grille_version_id"])
    op.create_index("ix_evaluations_statut", "evaluations", ["statut"])
    op.create_index(
        "ix_evaluations_evaluator_statut",
        "evaluations",
        ["evaluator_id", "statut"],
    )
    op.create_index(
        "ix_evaluations_grille_version_statut",
        "evaluations",
        ["grille_version_id", "statut"],
    )

    op.create_table(
        "evaluation_notes",
        sa.Column("evaluation_id", sa.BigInteger(), nullable=False),
        sa.Column("critere_id", sa.BigInteger(), nullable=False),
        sa.Column("note", sa.SmallInteger(), nullable=True),
        sa.Column(
            "observation",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.CheckConstraint(
            "note IS NULL OR (note >= 1 AND note <= 5)",
            name="ck_evaluation_notes_note_range",
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_id"],
            ["evaluations.id"],
            name="fk_evaluation_notes_evaluation_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["critere_id"],
            ["demande_criteria.id"],
            name="fk_evaluation_notes_critere_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("evaluation_id", "critere_id"),
    )
    op.create_index("ix_evaluation_notes_evaluation_id", "evaluation_notes", ["evaluation_id"])
    op.create_index("ix_evaluation_notes_critere_id", "evaluation_notes", ["critere_id"])

    op.create_table(
        "notifications",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("candidat_id", sa.BigInteger(), nullable=True),
        sa.Column("recipient_email", sa.String(length=320), nullable=False),
        sa.Column(
            "canal",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'email'"),
        ),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("body_html", sa.Text(), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("canal IN ('email')", name="ck_notifications_canal"),
        sa.CheckConstraint(
            "event_type IN ("
            "'entretien.convocation', "
            "'entretien.confirmation', "
            "'entretien.changement_plage', "
            "'entretien.desistement_urgence', "
            "'candidature.changement_etape', "
            "'entretien.report_a_traiter', "
            "'entretien.annulation'"
            ")",
            name="ck_notifications_event_type",
        ),
        sa.CheckConstraint("status IN ('SENT', 'FAILED')", name="ck_notifications_status"),
        sa.CheckConstraint(
            "btrim(recipient_email) <> ''",
            name="ck_notifications_recipient_non_empty",
        ),
        sa.CheckConstraint(
            "btrim(idempotency_key) <> ''",
            name="ck_notifications_idempotency_non_empty",
        ),
        sa.CheckConstraint(
            "status <> 'SENT' OR sent_at IS NOT NULL",
            name="ck_notifications_sent_at_required",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_notifications_user_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["candidat_id"],
            ["candidats.id"],
            name="fk_notifications_candidat_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_notifications_idempotency_key"),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_candidat_id", "notifications", ["candidat_id"])
    op.create_index("ix_notifications_recipient_email", "notifications", ["recipient_email"])
    op.create_index("ix_notifications_event_type", "notifications", ["event_type"])
    op.create_index("ix_notifications_status", "notifications", ["status"])
    op.create_index("ix_notifications_created_at", "notifications", ["created_at"])
    op.create_index("ix_notifications_user_created", "notifications", ["user_id", "created_at"])
    op.create_index(
        "ix_notifications_candidat_created",
        "notifications",
        ["candidat_id", "created_at"],
    )
    op.create_index(
        "ix_notifications_recipient_created",
        "notifications",
        ["recipient_email", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("notifications")
    op.drop_table("evaluation_notes")
    op.drop_table("evaluations")
