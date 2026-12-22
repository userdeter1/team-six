"""Dépendances FastAPI réutilisables : `get_current_user` et `require_roles`."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.db import SessionDep
from recrutement_api.core.security import TokenValidationError, decode_access_token
from recrutement_api.modules.auth.models import UserRole
from recrutement_api.modules.auth.schemas import AuthenticatedUser
from recrutement_api.modules.auth.service import get_active_user, to_authenticated_user

_bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    session: SessionDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthenticatedUser:
    """Vérifie le JWT Bearer et charge l'utilisateur actif (401 si absent/invalide)."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentification requise.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = decode_access_token(credentials.credentials, settings=settings)
    except TokenValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Jeton d'accès invalide ou expiré.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = get_active_user(session, claims.user_id)
    if user is None or user.role != claims.role:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalide.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return to_authenticated_user(user)


CurrentUserDep = Annotated[AuthenticatedUser, Depends(get_current_user)]


def require_roles(
    *roles: UserRole | str,
) -> Callable[[AuthenticatedUser], AuthenticatedUser]:
    """Vérifie côté serveur que l'utilisateur possède l'un des rôles autorisés (403 sinon)."""
    allowed = frozenset(role.value if isinstance(role, UserRole) else str(role) for role in roles)

    def _dependency(current_user: CurrentUserDep) -> AuthenticatedUser:
        if current_user.role.value not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Accès interdit : droits insuffisants.",
            )
        return current_user

    return _dependency
