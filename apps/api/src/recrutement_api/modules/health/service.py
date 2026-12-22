"""Vérification de la disponibilité de la base de données."""

import logging

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session

logger = logging.getLogger(__name__)


def database_is_reachable(session: Session) -> bool:
    try:
        session.connection().execute(text("SELECT 1"))
    except DBAPIError:
        # La sonde transforme la panne en statut "unreachable" : c'est sa raison d'être.
        logger.exception("Base de données injoignable")
        return False
    return True
