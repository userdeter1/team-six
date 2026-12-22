"""Exceptions métier du module documents (stockage sécurisé & cloisonnement ABAC)."""

from fastapi import status


class DocumentError(Exception):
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


class DocumentNotFoundError(DocumentError):
    def __init__(
        self,
        message: str = "Document introuvable.",
        *,
        code: str = "DOCUMENT_NOT_FOUND",
    ) -> None:
        super().__init__(message, code=code, status_code=status.HTTP_404_NOT_FOUND)


class DocumentForbiddenError(DocumentError):
    def __init__(
        self,
        message: str = "Accès documentaire interdit par la politique de sécurité.",
        *,
        code: str = "DOCUMENT_ACCESS_DENIED",
    ) -> None:
        super().__init__(message, code=code, status_code=status.HTTP_403_FORBIDDEN)


class DocumentValidationError(DocumentError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "DOCUMENT_VALIDATION_ERROR",
        field: str | None = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            field=field,
        )


class DocumentTooLargeError(DocumentError):
    def __init__(
        self,
        message: str = "Le fichier dépasse la taille maximale autorisée (10 Mo).",
        *,
        code: str = "DOCUMENT_TOO_LARGE",
        field: str | None = "file",
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            field=field,
        )


class DocumentUnsupportedMediaTypeError(DocumentError):
    def __init__(
        self,
        message: str = "Type de fichier non autorisé (contenu vérifié : PDF, DOCX, PNG ou JPEG).",
        *,
        code: str = "UNSUPPORTED_MEDIA_TYPE",
        field: str | None = "file",
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            field=field,
        )
