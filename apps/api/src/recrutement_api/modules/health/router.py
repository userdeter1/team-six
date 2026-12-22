"""Routes HTTP du module health."""

from fastapi import APIRouter, Response, status

from recrutement_api.core.db import SessionDep
from recrutement_api.modules.health.schemas import HealthRead
from recrutement_api.modules.health.service import database_is_reachable

router = APIRouter(prefix="/health", tags=["health"])


@router.get(
    "",
    response_model=HealthRead,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthRead}},
    summary="État de l'API et de la base de données",
)
def read_health(session: SessionDep, response: Response) -> HealthRead:
    if database_is_reachable(session):
        return HealthRead(status="ok", database="ok")
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthRead(status="degraded", database="unreachable")
