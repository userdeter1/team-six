"""Schémas Pydantic (contrats d'entrée et de sortie) du module auth & administration comptes."""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from recrutement_api.modules.auth.models import UserRole

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 10


def _check_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not _EMAIL_RE.match(cleaned):
        raise ValueError("Adresse email invalide.")
    return cleaned


def _check_password_strength(value: str) -> str:
    if len(value) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Le mot de passe doit contenir au moins {MIN_PASSWORD_LENGTH} caractères."
        )
    has_letter = any(ch.isalpha() for ch in value)
    has_digit = any(ch.isdigit() for ch in value)
    if not (has_letter and has_digit):
        raise ValueError("Le mot de passe doit contenir au moins une lettre et un chiffre.")
    return value


class AuthenticatedUser(BaseModel):
    """Identité vérifiée injectée dans les routes protégées (jamais `password_hash`)."""

    model_config = ConfigDict(frozen=True)

    id: int
    email: str
    nom: str
    prenom: str
    role: UserRole
    department_id: int | None
    actif: bool


class UserSummary(BaseModel):
    """Projection légère exposée aux autres modules (ex. `organisation`)."""

    model_config = ConfigDict(frozen=True)

    id: int
    email: str
    nom: str
    prenom: str
    role: UserRole
    department_id: int | None


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    nom: str
    prenom: str
    role: UserRole
    department_id: int | None
    actif: bool
    created_at: datetime


class LoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _check_email(value)


class CandidateRegisterRequest(BaseModel):
    """Auto-inscription publique strictement limitée au rôle `candidat`."""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=320)
    nom: str = Field(min_length=1, max_length=120)
    prenom: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=256)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _check_email(value)

    @field_validator("password")
    @classmethod
    def _validate_password(cls, value: str) -> str:
        return _check_password_strength(value)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 — schéma OAuth2, pas un secret.
    expires_in: int
    user: UserRead


class MessageResponse(BaseModel):
    message: str


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=256)

    @field_validator("new_password")
    @classmethod
    def _validate_new_password(cls, value: str) -> str:
        return _check_password_strength(value)


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=320)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _check_email(value)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=256)

    @field_validator("new_password")
    @classmethod
    def _validate_new_password(cls, value: str) -> str:
        return _check_password_strength(value)


class AdminUserCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=320)
    nom: str = Field(min_length=1, max_length=120)
    prenom: str = Field(min_length=1, max_length=120)
    role: UserRole
    department_id: int | None = Field(default=None, ge=1)
    department_name: str | None = Field(default=None, min_length=2, max_length=120)
    password: str | None = Field(default=None, min_length=MIN_PASSWORD_LENGTH, max_length=256)
    send_invitation_email: bool = True

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return _check_email(value)

    @field_validator("password")
    @classmethod
    def _validate_password(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _check_password_strength(value)


class AdminUserUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nom: str | None = Field(default=None, min_length=1, max_length=120)
    prenom: str | None = Field(default=None, min_length=1, max_length=120)
    role: UserRole | None = None
    department_id: int | None = Field(default=None, ge=1)
    clear_department: bool = False
    actif: bool | None = None


class AdminUserListRead(BaseModel):
    items: list[UserRead]
    total: int
    limit: int
    offset: int


class AdminResetPasswordResponse(BaseModel):
    message: str
    email_sent: bool
    email_error: str | None = None
    reset_url: str | None = None


class AdminUserCreatedRead(UserRead):
    email_sent: bool = False
    email_error: str | None = None
    temporary_password: str | None = None
