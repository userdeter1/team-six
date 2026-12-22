"""Modules métier de l'API.

Chaque module est autonome : `router.py` (HTTP), `service.py` (règles métier),
`models.py` (tables SQLModel), `schemas.py` (contrats d'entrée et de sortie).
Un module n'importe jamais le `models.py` d'un autre module : il passe par son service.
"""

import importlib
import importlib.util
import pkgutil

from fastapi import APIRouter

from recrutement_api.modules.analytics import router as analytics
from recrutement_api.modules.assistant import router as assistant
from recrutement_api.modules.audit import router as audit
from recrutement_api.modules.auth import router as auth
from recrutement_api.modules.candidatures import public_router as carrieres
from recrutement_api.modules.candidatures import router as candidatures
from recrutement_api.modules.decisions import router as decisions
from recrutement_api.modules.demandes import router as demandes
from recrutement_api.modules.documents import router as documents
from recrutement_api.modules.entretiens import router as entretiens
from recrutement_api.modules.evaluations import router as evaluations
from recrutement_api.modules.health import router as health
from recrutement_api.modules.notifications import router as notifications
from recrutement_api.modules.offres import router as offres
from recrutement_api.modules.organisation import router as organisation

ROUTERS: tuple[APIRouter, ...] = (
    health.router,
    auth.router,
    auth.admin_router,
    organisation.router,
    organisation.me_router,
    demandes.router,
    offres.router,
    candidatures.router,
    carrieres.router,
    documents.router,
    entretiens.router,
    evaluations.router,
    decisions.router,
    notifications.router,
    audit.router,
    analytics.router,
    assistant.router,
)


def import_models() -> None:
    """Importe le `models.py` de chaque module pour remplir `SQLModel.metadata` (Alembic)."""
    for module in pkgutil.iter_modules(__path__):
        name = f"{__name__}.{module.name}.models"
        if importlib.util.find_spec(name) is not None:
            importlib.import_module(name)
