"""Point d'entrée ASGI : `uvicorn recrutement_api.main:app`."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from recrutement_api import __version__
from recrutement_api.core.config import Settings, get_settings
from recrutement_api.core.errors import register_error_handlers
from recrutement_api.core.logging import configure_logging
from recrutement_api.core.security import add_security_headers
from recrutement_api.modules import ROUTERS

API_PREFIX = "/api"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    # La documentation interactive n'est pas exposée en production.
    docs_enabled = not settings.is_production
    app = FastAPI(
        title="Doxa Recrutement API",
        version=__version__,
        docs_url=f"{API_PREFIX}/docs" if docs_enabled else None,
        openapi_url=f"{API_PREFIX}/openapi.json" if docs_enabled else None,
        redoc_url=None,
    )

    register_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.middleware("http")(add_security_headers)
    for router in ROUTERS:
        app.include_router(router, prefix=API_PREFIX)

    return app


app = create_app()
