"""Schémas Pydantic du module documents (aucune exposition de `chemin_stockage`)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from recrutement_api.modules.documents.models import DocumentMime, DocumentType


class DocumentRead(BaseModel):
    """Métadonnées publiques d'une pièce jointe (ne divulgue jamais `chemin_stockage`)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    candidature_id: int
    type: DocumentType
    nom_fichier: str
    mime: DocumentMime
    taille_octets: int
    sha256: str
    indexe_le: datetime | None
    created_at: datetime


class DocumentListRead(BaseModel):
    """Liste paginée des documents d'une candidature."""

    items: list[DocumentRead]
    total: int
    limit: int
    offset: int
