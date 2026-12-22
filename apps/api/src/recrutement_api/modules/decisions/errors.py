"""Exceptions métier du module decisions."""

from fastapi import status


class DecisionError(Exception):
    """Erreur métier traduite proprement en réponse HTTP JSON."""

    def __init__(
        self,
        message: str,
        *,
        code: str,
        status_code: int,
        field: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.field = field


class DecisionNotFoundError(DecisionError):
    def __init__(self, message: str, *, code: str = "NOT_FOUND") -> None:
        super().__init__(message, code=code, status_code=status.HTTP_404_NOT_FOUND)


class DecisionForbiddenError(DecisionError):
    def __init__(self, message: str, *, code: str = "FORBIDDEN") -> None:
        super().__init__(message, code=code, status_code=status.HTTP_403_FORBIDDEN)


class DecisionConflictError(DecisionError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "CONFLICT",
        field: str | None = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_409_CONFLICT,
            field=field,
        )


class DecisionValidationError(DecisionError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "VALIDATION_ERROR",
        field: str | None = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            field=field,
        )


class DecisionDependencyNotConfiguredError(DecisionError):
    def __init__(self, dependency: str) -> None:
        super().__init__(
            f"Le service '{dependency}' n'est pas encore câblé sur cet environnement.",
            code="DEPENDENCY_NOT_CONFIGURED",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
