"""Stockage sécurisé des CV/pièces, cloisonnement ABAC et révocation automatique (BE-07)."""

from recrutement_api.modules.documents.models import (
    EMBEDDING_DIMENSION,
    MAX_DOCUMENT_SIZE_BYTES,
    DocumentMime,
    DocumentType,
    ExperienceType,
)
from recrutement_api.modules.documents.ports import (
    EvaluatorAssignmentPort,
    SqlEvaluatorAssignmentPort,
    get_evaluator_assignment_port,
)
from recrutement_api.modules.documents.schemas import DocumentListRead, DocumentRead
from recrutement_api.modules.documents.service import (
    EVALUATEUR_INTERNE_ALLOWED_STATUTS,
    MANAGER_ALLOWED_STATUTS,
    check_document_access,
    get_accessible_candidature_ids,
)

__all__ = [
    "EMBEDDING_DIMENSION",
    "EVALUATEUR_INTERNE_ALLOWED_STATUTS",
    "MANAGER_ALLOWED_STATUTS",
    "MAX_DOCUMENT_SIZE_BYTES",
    "DocumentListRead",
    "DocumentMime",
    "DocumentRead",
    "DocumentType",
    "EvaluatorAssignmentPort",
    "ExperienceType",
    "SqlEvaluatorAssignmentPort",
    "check_document_access",
    "get_accessible_candidature_ids",
    "get_evaluator_assignment_port",
]
