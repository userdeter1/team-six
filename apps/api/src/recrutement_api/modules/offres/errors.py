"""Exceptions métier du module offres & stratégie de diffusion."""

from fastapi import status


class OffreError(Exception):
    """Erreur métier traduite proprement en réponse HTTP JSON `{error, code, champ}`."""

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


class OffreNotFoundError(OffreError):
    def __init__(self, message: str = "Offre introuvable.", *, code: str = "NOT_FOUND") -> None:
        super().__init__(message, code=code, status_code=status.HTTP_404_NOT_FOUND)


class OffreForbiddenError(OffreError):
    def __init__(self, message: str, *, code: str = "FORBIDDEN") -> None:
        super().__init__(message, code=code, status_code=status.HTTP_403_FORBIDDEN)


class OffreConflictError(OffreError):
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


class OffreValidationError(OffreError):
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
