"""Exceptions métier structurées du module entretiens & disponibilités."""

from typing import Any

from fastapi import status


class EntretienError(Exception):
    """Erreur métier de base convertie proprement à la frontière HTTP."""

    def __init__(
        self,
        message: str,
        *,
        code: str,
        status_code: int,
        field: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.field = field
        self.details = details


class EntretienUnauthorizedError(EntretienError):
    def __init__(
        self,
        message: str = "Authentification requise ou jeton de créneau invalide.",
        *,
        code: str = "UNAUTHORIZED",
    ) -> None:
        super().__init__(message, code=code, status_code=status.HTTP_401_UNAUTHORIZED)


class EntretienForbiddenError(EntretienError):
    def __init__(
        self,
        message: str = "Accès interdit : droits insuffisants pour cette opération.",
        *,
        code: str = "FORBIDDEN",
    ) -> None:
        super().__init__(message, code=code, status_code=status.HTTP_403_FORBIDDEN)


class EntretienNotFoundError(EntretienError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "NOT_FOUND",
    ) -> None:
        super().__init__(message, code=code, status_code=status.HTTP_404_NOT_FOUND)


class EntretienConflictError(EntretienError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "SCHEDULE_CONFLICT",
        field: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_409_CONFLICT,
            field=field,
            details=details,
        )


class EntretienValidationError(EntretienError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "VALIDATION_ERROR",
        field: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            field=field,
            details=details,
        )
