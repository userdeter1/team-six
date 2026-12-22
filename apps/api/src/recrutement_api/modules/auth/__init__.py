"""Authentification JWT, gestion des sessions et dépendances RBAC."""

from recrutement_api.modules.auth.dependencies import (
    CurrentUserDep,
    get_current_user,
    require_roles,
)
from recrutement_api.modules.auth.models import (
    ASSISTANT_ALLOWED_ROLES,
    EVALUATOR_ROLES,
    INTERNAL_ROLES,
    UserRole,
)
from recrutement_api.modules.auth.schemas import AuthenticatedUser, UserSummary

__all__ = [
    "ASSISTANT_ALLOWED_ROLES",
    "EVALUATOR_ROLES",
    "INTERNAL_ROLES",
    "AuthenticatedUser",
    "CurrentUserDep",
    "UserRole",
    "UserSummary",
    "get_current_user",
    "require_roles",
]
