"""Modèle SQLModel append-only du module audit (`audit_logs`).

Aucune méthode de modification ou de suppression n'est exposée sur ce modèle,
et un trigger PostgreSQL (`trg_audit_logs_immutable`) rejette tout `UPDATE`/`DELETE`.
Les identifiants vers `demandes`, `offres`, `users` et `fiche_versions` sont des
colonnes `BIGINT` indexées sans contrainte FK SQL tant que BE-01 (#2), BE-03 (#4)
et BE-04 (#5) ne sont pas fusionnés sur `main`.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class AuditDecisionMode(StrEnum):
    DOUBLE_VALIDATION = "DOUBLE_VALIDATION"
    DRH_UNILATERAL_OVERRIDE = "DRH_UNILATERAL_OVERRIDE"


class AuditLog(SQLModel, table=True):
    """Événement d'audit immuable (INSERT uniquement)."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint("btrim(entity_type) <> ''", name="ck_audit_logs_entity_type_non_empty"),
        CheckConstraint("btrim(action) <> ''", name="ck_audit_logs_action_non_empty"),
        CheckConstraint("btrim(actor_role) <> ''", name="ck_audit_logs_actor_role_non_empty"),
        CheckConstraint(
            "decision_mode IS NULL OR decision_mode IN "
            "('DOUBLE_VALIDATION', 'DRH_UNILATERAL_OVERRIDE')",
            name="ck_audit_logs_decision_mode",
        ),
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
        Index("ix_audit_logs_created_at_id", "created_at", "id"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    # FK logiques sans contrainte SQL tant que BE-03 (#4) / BE-04 (#5) ne sont pas fusionnés.
    demande_id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, nullable=True, index=True),
    )
    offre_id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, nullable=True, index=True),
    )
    entity_type: str = Field(
        sa_column=Column(String(64), nullable=False),
    )
    entity_id: int = Field(
        sa_column=Column(BigInteger, nullable=False),
    )
    action: str = Field(
        sa_column=Column(String(128), nullable=False, index=True),
    )
    actor_id: int = Field(
        sa_column=Column(BigInteger, nullable=False, index=True),
    )
    actor_role: str = Field(
        sa_column=Column(String(32), nullable=False, index=True),
    )
    old_status: str | None = Field(
        default=None,
        sa_column=Column(String(64), nullable=True),
    )
    new_status: str | None = Field(
        default=None,
        sa_column=Column(String(64), nullable=True),
    )
    decision_mode: str | None = Field(
        default=None,
        sa_column=Column(String(32), nullable=True),
    )
    motif: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    fiche_version_id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, nullable=True),
    )
    via_ia: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false", index=True),
    )
    metadata_json: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False, server_default="{}"),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )
