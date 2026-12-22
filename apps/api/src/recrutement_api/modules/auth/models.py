"""Modèles SQLModel du module auth : utilisateurs, refresh tokens et réinitialisation MDP."""

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    String,
    Text,
    func,
)
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class UserRole(StrEnum):
    MANAGER = "manager"
    DRH = "drh"
    RECRUTEUR = "recruteur"
    EVALUATEUR_INTERNE = "evaluateur_interne"
    EVALUATEUR = "evaluateur"
    CANDIDAT = "candidat"
    ADMIN = "admin"


INTERNAL_ROLES: frozenset[UserRole] = frozenset(
    {
        UserRole.MANAGER,
        UserRole.DRH,
        UserRole.RECRUTEUR,
        UserRole.EVALUATEUR_INTERNE,
        UserRole.EVALUATEUR,
        UserRole.ADMIN,
    }
)

EVALUATOR_ROLES: frozenset[UserRole] = frozenset({UserRole.EVALUATEUR, UserRole.EVALUATEUR_INTERNE})

ASSISTANT_ALLOWED_ROLES: frozenset[UserRole] = frozenset(
    {
        UserRole.MANAGER,
        UserRole.DRH,
        UserRole.RECRUTEUR,
        UserRole.EVALUATEUR_INTERNE,
        UserRole.EVALUATEUR,
        UserRole.ADMIN,
    }
)


class User(SQLModel, table=True):
    """Compte utilisateur Doxa ou candidat (mot de passe haché en argon2id)."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
        CheckConstraint(
            "role IN ('manager', 'drh', 'recruteur', 'evaluateur_interne', "
            "'evaluateur', 'candidat', 'admin')",
            name="ck_users_role",
        ),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    email: str = Field(
        sa_column=Column(String(320), nullable=False, unique=True, index=True),
    )
    nom: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    prenom: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    role: str = Field(
        sa_column=Column(String(32), nullable=False, index=True),
    )
    # FK déclarée par nom de table (règle CONTRIBUTING.md : zéro import de models inter-modules).
    department_id: int | None = Field(
        default=None,
        sa_column=Column(
            BigInteger,
            ForeignKey("departments.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    password_hash: str = Field(
        sa_column=Column(Text, nullable=False),
    )
    actif: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default="true"),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class RefreshToken(SQLModel, table=True):
    """Jeton de rafraîchissement persisté sous forme d'empreinte SHA-256."""

    __tablename__ = "refresh_tokens"

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    user_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    token_hash: str = Field(
        sa_column=Column(String(64), nullable=False, unique=True, index=True),
    )
    expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    revoked_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


class PasswordResetToken(SQLModel, table=True):
    """Jeton à usage unique (SHA-256, 30 min) pour réinitialisation ou activation de compte."""

    __tablename__ = "password_reset_tokens"

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    user_id: int = Field(
        sa_column=Column(
            BigInteger,
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    token_hash: str = Field(
        sa_column=Column(String(64), nullable=False, unique=True, index=True),
    )
    expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True),
    )
    used_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now()),
    )
