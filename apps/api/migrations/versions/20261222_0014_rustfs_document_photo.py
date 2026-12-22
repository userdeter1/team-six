"""Ajoute le type document `photo` (photo candidat stockée dans RustFS S3).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_documents_type", "documents", type_="check")
    op.create_check_constraint(
        "ck_documents_type",
        "documents",
        "type IN ('cv', 'lettre', 'diplome', 'certificat', 'photo', 'autre')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_documents_type", "documents", type_="check")
    op.create_check_constraint(
        "ck_documents_type",
        "documents",
        "type IN ('cv', 'lettre', 'diplome', 'certificat', 'autre')",
    )
