"""Exceptions métier du module audit."""

from fastapi import status


class AuditError(Exception):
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


class AuditForbiddenError(AuditError):
    def __init__(self, message: str, *, code: str = "AUDIT_FORBIDDEN") -> None:
        super().__init__(message, code=code, status_code=status.HTTP_403_FORBIDDEN)


class AuditValidationError(AuditError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "AUDIT_VALIDATION_ERROR",
        field: str | None = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            field=field,
        )


class AuditDependencyNotConfiguredError(AuditError):
    def __init__(self, dependency: str) -> None:
        super().__init__(
            f"Le service '{dependency}' n'est pas encore câblé sur cet environnement.",
            code="DEPENDENCY_NOT_CONFIGURED",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
