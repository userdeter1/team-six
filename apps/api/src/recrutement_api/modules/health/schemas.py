"""Contrat de réponse de la sonde de santé."""

from typing import Literal

from pydantic import BaseModel


class HealthRead(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "unreachable"]
