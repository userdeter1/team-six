"""Erreurs métier typées du module notifications (BE-09 / issue #10)."""

from typing import Any

from fastapi import status


class NotificationError(Exception):
    """Classe mère des erreurs métier du module notifications."""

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


class NotificationNotFoundError(NotificationError):
    def __init__(
        self,
        message: str = "Notification introuvable.",
        *,
        code: str = "NOTIFICATION_NOT_FOUND",
    ) -> None:
        super().__init__(message, code=code, status_code=status.HTTP_404_NOT_FOUND)


class NotificationForbiddenError(NotificationError):
    def __init__(
        self,
        message: str = "Accès interdit à cette notification.",
        *,
        code: str = "NOTIFICATION_FORBIDDEN",
    ) -> None:
        super().__init__(message, code=code, status_code=status.HTTP_403_FORBIDDEN)


class NotificationValidationError(NotificationError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "NOTIFICATION_VALIDATION_ERROR",
        field: str | None = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            field=field,
        )
