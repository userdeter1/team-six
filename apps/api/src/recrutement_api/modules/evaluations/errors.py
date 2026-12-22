"""Erreurs métier typées du module evaluations (Étape 7, BE-09 / issue #10)."""

from typing import Any

from fastapi import status


class EvaluationError(Exception):
    """Classe mère des erreurs métier du module evaluations."""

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


class EvaluationNotFoundError(EvaluationError):
    def __init__(
        self,
        message: str = "Évaluation introuvable.",
        *,
        code: str = "NOT_FOUND",
    ) -> None:
        super().__init__(message, code=code, status_code=status.HTTP_404_NOT_FOUND)


class EvaluationForbiddenError(EvaluationError):
    def __init__(
        self,
        message: str = "Accès interdit à cette grille d'évaluation.",
        *,
        code: str = "FORBIDDEN",
    ) -> None:
        super().__init__(message, code=code, status_code=status.HTTP_403_FORBIDDEN)


class EvaluationConflictError(EvaluationError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "CONFLICT",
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


class EvaluationValidationError(EvaluationError):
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
