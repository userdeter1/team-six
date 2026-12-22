"""Sécurité HTTP, hachage argon2id et gestion des jetons JWT / refresh."""

import hashlib
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Request, Response

from recrutement_api.core.config import Settings

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
}

# Paramètres argon2id conformes aux recommandations OWASP.
_PASSWORD_HASHER = PasswordHasher(type=Type.ID)
# Hachage factice généré au démarrage pour atténuer l'énumération d'emails par temps de réponse.
_DUMMY_PASSWORD_HASH = _PASSWORD_HASHER.hash(secrets.token_urlsafe(32))

TOKEN_TYPE_ACCESS = "access"  # noqa: S105 — identifiant de type de jeton JWT, pas un secret.


class TokenValidationError(Exception):
    """Jetons JWT absents, expirés, malformés ou de type inattendu."""


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    user_id: int
    role: str
    jti: str
    expires_at: datetime


async def add_security_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    return response


def hash_password(plain_password: str) -> str:
    return _PASSWORD_HASHER.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _PASSWORD_HASHER.verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def verify_dummy_password(plain_password: str) -> None:
    """Exécute une vérification factice afin d'égaliser le temps de réponse."""
    verify_password(plain_password, _DUMMY_PASSWORD_HASH)


def password_needs_rehash(password_hash: str) -> bool:
    return _PASSWORD_HASHER.check_needs_rehash(password_hash)


def create_access_token(
    *,
    user_id: int,
    role: str,
    settings: Settings,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    issued_at = now or datetime.now(UTC)
    expires_at = issued_at + timedelta(minutes=settings.jwt_access_token_expire_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "type": TOKEN_TYPE_ACCESS,
        "jti": secrets.token_urlsafe(16),
        "iat": issued_at,
        "exp": expires_at,
    }
    encoded = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return encoded, expires_at


def decode_access_token(token: str, *, settings: Settings) -> AccessTokenClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "role", "type", "jti", "iat", "exp"]},
        )
    except jwt.PyJWTError as exc:
        raise TokenValidationError("Jeton d'accès invalide ou expiré.") from exc

    if payload.get("type") != TOKEN_TYPE_ACCESS:
        raise TokenValidationError("Type de jeton invalide.")

    raw_sub = payload.get("sub")
    raw_role = payload.get("role")
    raw_jti = payload.get("jti")
    raw_exp = payload.get("exp")
    if (
        not isinstance(raw_sub, str)
        or not isinstance(raw_role, str)
        or not isinstance(raw_jti, str)
    ):
        raise TokenValidationError("Revendications du jeton invalides.")

    try:
        user_id = int(raw_sub)
    except ValueError as exc:
        raise TokenValidationError("Identifiant utilisateur du jeton invalide.") from exc

    if not isinstance(raw_exp, (int, float)):
        raise TokenValidationError("Date d'expiration du jeton invalide.")

    return AccessTokenClaims(
        user_id=user_id,
        role=raw_role,
        jti=raw_jti,
        expires_at=datetime.fromtimestamp(raw_exp, tz=UTC),
    )


def generate_refresh_token() -> tuple[str, str]:
    """Retourne `(token_en_clair, sha256_hex)`. Seul le hash est persisté en base."""
    raw_token = secrets.token_urlsafe(48)
    return raw_token, hash_refresh_token(raw_token)


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
