"""Schémas Pydantic (contrats d'entrée et de sortie) du module audit."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from recrutement_api.modules.audit.models import AuditDecisionMode


class TimelineSortOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"


class AuditLogRead(BaseModel):
    """Représentation en lecture seule d'une ligne `audit_logs`."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    demande_id: int | None
    offre_id: int | None
    entity_type: str
    entity_id: int
    action: str
    actor_id: int
    actor_role: str
    old_status: str | None
    new_status: str | None
    decision_mode: AuditDecisionMode | None
    motif: str | None
    fiche_version_id: int | None
    via_ia: bool
    metadata_json: dict[str, Any]
    created_at: datetime


class AuditTimelineFilters(BaseModel):
    """Filtres applicables à la consultation de la timeline d'audit."""

    model_config = ConfigDict(str_strip_whitespace=True)

    demande_id: int | None = Field(default=None, ge=1)
    offre_id: int | None = Field(default=None, ge=1)
    entity_type: str | None = Field(default=None, min_length=1, max_length=64)
    actor_role: str | None = Field(default=None, min_length=1, max_length=32)
    action: str | None = Field(default=None, min_length=1, max_length=128)
    via_ia: bool | None = None
    order: TimelineSortOrder = TimelineSortOrder.ASC
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class AuditTimelineResponse(BaseModel):
    items: list[AuditLogRead]
    total: int
    limit: int
    offset: int
    order: TimelineSortOrder
