"""Schémas Pydantic (contrats d'entrée et de sortie) du module organisation."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from recrutement_api.modules.auth import UserRole
from recrutement_api.modules.organisation.models import CriteriaCategory


class DepartmentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nom: str = Field(min_length=2, max_length=120)
    langues_defaut: list[str] = Field(default_factory=list)
    criteres_defaut: list[dict[str, Any]] = Field(default_factory=list)


class DepartmentUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nom: str | None = Field(default=None, min_length=2, max_length=120)
    langues_defaut: list[str] | None = None
    criteres_defaut: list[dict[str, Any]] | None = None


class CompetenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    libelle: str
    categorie: str | None


class CompetenceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    libelle: str = Field(min_length=2, max_length=120)
    categorie: str | None = Field(default=None, max_length=64)


class UserCompetenceAssignItem(BaseModel):
    competence_id: int = Field(ge=1)
    niveau: int = Field(ge=1, le=5)


class UserCompetencesUpdate(BaseModel):
    competences: list[UserCompetenceAssignItem] = Field(default_factory=list)


class CriteriaCatalogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    department_id: int
    libelle: str
    categorie_defaut: CriteriaCategory
    description: str | None
    created_at: datetime


class DepartmentRead(BaseModel):
    id: int
    nom: str
    criteres_defaut: list[dict[str, Any]]
    langues_defaut: list[str]
    created_at: datetime


class DepartmentDetailRead(DepartmentRead):
    criteria_catalog: list[CriteriaCatalogRead]


class DepartmentListRead(BaseModel):
    items: list[DepartmentRead]
    total: int
    limit: int
    offset: int


class UserCompetenceRead(BaseModel):
    competence_id: int
    libelle: str
    categorie: str | None
    niveau: int


class EvaluatorRead(BaseModel):
    id: int
    email: str
    nom: str
    prenom: str
    role: UserRole
    department_id: int | None
    competences: list[UserCompetenceRead]


class EvaluatorListRead(BaseModel):
    items: list[EvaluatorRead]
    total: int
    limit: int
    offset: int


class PerimetreRead(BaseModel):
    """Résumé du périmètre et des droits d'un utilisateur pour le Frontend et l'IA."""

    user_id: int
    email: str
    nom: str
    prenom: str
    role: UserRole
    department_id: int | None
    department_nom: str | None
    is_internal: bool
    can_use_assistant: bool
    eligible_evaluateur: bool
    allowed_actions: list[str]
    competences: list[UserCompetenceRead]
