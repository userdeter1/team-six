"""Schémas Pydantic (contrats d'entrée et de sortie) du module demandes."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from recrutement_api.modules.demandes.models import (
    CritereCategorie,
    DemandeCause,
    DemandeStatus,
    ModeVerification,
)


class LieuRepartition(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    wilaya: str = Field(min_length=1, max_length=120)
    nb_postes: int = Field(gt=0, le=500)


class LangueExigee(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    langue: str = Field(min_length=1, max_length=64)
    niveau: str = Field(min_length=1, max_length=32)
    categorie: CritereCategorie = CritereCategorie.INDISPENSABLE


class CritereInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    libelle: str = Field(min_length=1, max_length=255)
    competence_id: int | None = Field(default=None, ge=1)
    categorie: CritereCategorie
    rang: int = Field(ge=1, le=100)
    poids: Decimal | None = Field(default=None, gt=0, le=100)
    mode_verification: ModeVerification = ModeVerification.ENTRETIEN
    description: str | None = Field(default=None, max_length=1000)


class FicheVersionInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    cause: DemandeCause
    poste_remplace: str | None = Field(default=None, max_length=255)
    justification: str = Field(min_length=1, max_length=4000)
    intitule: str = Field(min_length=1, max_length=255)
    missions: str = Field(min_length=1, max_length=8000)
    responsabilites: str = Field(min_length=1, max_length=8000)
    nb_postes: int = Field(gt=0, le=500)
    lieux: list[LieuRepartition] = Field(min_length=1)
    experience_min_mois: int = Field(default=0, ge=0, le=600)
    langues: list[LangueExigee] = Field(default_factory=list)
    date_souhaitee: date | None = None
    type_contrat: str | None = Field(default=None, max_length=64)
    criteres: list[CritereInput] = Field(min_length=1)


class DemandeCreate(FicheVersionInput):
    department_id: int = Field(ge=1)
    soumettre_immediatement: bool = False


class PrecisionQuestionInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(min_length=3, max_length=2000)
    champ_vise: str | None = Field(default=None, max_length=64)


class PrecisionReponseInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    precision_id: int = Field(ge=1)
    reponse: str = Field(min_length=1, max_length=4000)


class RepondrePrecisionsRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    reponses: list[PrecisionReponseInput] = Field(default_factory=list)
    nouvelle_version: FicheVersionInput


class ExamenDecision(StrEnum):
    VALIDER = "VALIDER"
    PRECISION_DEMANDEE = "PRECISION_DEMANDEE"
    REFUSER = "REFUSER"


class ExaminerDemandeRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    decision: ExamenDecision
    motif: str | None = Field(default=None, max_length=2000)
    questions: list[PrecisionQuestionInput] = Field(default_factory=list)


class NewVersionRequest(FicheVersionInput):
    model_config = ConfigDict(str_strip_whitespace=True)

    motif_modification: str = Field(min_length=3, max_length=2000)


class DemandeCritereRead(BaseModel):
    id: int
    fiche_version_id: int
    libelle: str
    competence_id: int | None
    categorie: CritereCategorie
    rang: int
    poids: Decimal
    mode_verification: ModeVerification
    description: str | None


class FicheVersionRead(BaseModel):
    id: int
    demande_id: int
    numero: int
    cause: DemandeCause
    poste_remplace: str | None
    justification: str
    intitule: str
    missions: str
    responsabilites: str
    nb_postes: int
    lieux_json: list[LieuRepartition]
    experience_min_mois: int
    langues_json: list[LangueExigee]
    date_souhaitee: date | None
    type_contrat: str | None
    locked_at: datetime | None
    author_id: int
    created_at: datetime
    criteres: list[DemandeCritereRead]


class DemandePrecisionRead(BaseModel):
    id: int
    demande_id: int
    fiche_version_id: int
    question: str
    champ_vise: str | None
    posee_par: int
    reponse: str | None
    repondu_le: datetime | None
    created_at: datetime


class DemandeSummaryRead(BaseModel):
    id: int
    department_id: int
    manager_id: int
    statut: DemandeStatus
    statut_libelle: str
    est_refusee: bool
    version_courante: int
    intitule_courant: str
    nb_postes_courant: int
    created_at: datetime


class DemandeListRead(BaseModel):
    items: list[DemandeSummaryRead]
    total: int
    limit: int
    offset: int


class DemandeDetailRead(BaseModel):
    id: int
    department_id: int
    manager_id: int
    statut: DemandeStatus
    statut_libelle: str
    est_refusee: bool
    version_courante: int
    created_at: datetime
    versions: list[FicheVersionRead]
    precisions: list[DemandePrecisionRead]


class DemandeSuiviItemRead(BaseModel):
    demande_id: int
    intitule: str
    department_nom: str | None = None
    statut_demande: DemandeStatus
    statut_libelle: str
    etape_courante: int = Field(ge=1, le=9)
    etape_libelle: str
    nb_postes: int
    version_courante: int
    created_at: datetime
    offre_id: int | None = None
    offre_statut: str | None = None
    precisions_en_attente: int = 0
    candidatures_total: int | None = None
    candidatures_preselectionnees: int | None = None
    entretiens_total: int | None = None
    entretiens_confirmes: int | None = None
    entretiens_a_reprogrammer: int | None = None
    role_resume: str


class DemandeSuiviListRead(BaseModel):
    role: str
    scope_description: str
    items: list[DemandeSuiviItemRead]
    total: int
