"""Modèles SQLModel du module organisation : départements, catalogue critères et compétences."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class CriteriaCategory(StrEnum):
    INDISPENSABLE = "INDISPENSABLE"
    FORMABLE = "FORMABLE"


class Department(SQLModel, table=True):
    """Département Doxa (Commercial, Tech & Data, Marketing, Finance...)."""

    __tablename__ = "departments"

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    nom: str = Field(
        sa_column=Column(String(120), nullable=False, unique=True),
    )
    criteres_defaut: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default="[]"),
    )
    langues_defaut: list[str] = Field(
        default_factory=list,
        sa_column=Column(ARRAY(Text), nullable=False, server_default="{}"),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class CriteriaCatalog(SQLModel, table=True):
    """Catalogue des critères réutilisables proposés par département."""

    __tablename__ = "criteria_catalog"
    __table_args__ = (
        UniqueConstraint("department_id", "libelle", name="uq_criteria_catalog_dept_libelle"),
        CheckConstraint(
            "categorie_defaut IN ('INDISPENSABLE', 'FORMABLE')",
            name="ck_criteria_catalog_categorie_defaut",
        ),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    department_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("departments.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    libelle: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    categorie_defaut: str = Field(
        default=CriteriaCategory.INDISPENSABLE.value,
        sa_column=Column(String(32), nullable=False),
    )
    description: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class Competence(SQLModel, table=True):
    """Référentiel des compétences permettant d'identifier les évaluateurs éligibles."""

    __tablename__ = "competences"

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    libelle: str = Field(
        sa_column=Column(Text, nullable=False, unique=True),
    )
    categorie: str | None = Field(
        default=None,
        sa_column=Column(String(64), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class UserCompetence(SQLModel, table=True):
    """Association N:M utilisateur ↔ compétence avec niveau 1..5 (éligible si >= 4)."""

    __tablename__ = "user_competences"
    __table_args__ = (
        CheckConstraint("niveau >= 1 AND niveau <= 5", name="ck_user_competences_niveau"),
    )

    # FK déclarée par nom de table (zéro import de auth.models).
    user_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    competence_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("competences.id", ondelete="CASCADE"),
            primary_key=True,
            index=True,
        ),
    )
    niveau: int = Field(
        sa_column=Column(SmallInteger, nullable=False),
    )
