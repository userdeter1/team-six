"""Ports (DIP) isolant le module `documents` des tables `entretiens` / `evaluation_assignments`.

Le module `entretiens` (BE-08 #9) vit dans son propre module et ne doit jamais voir ses modèles
importés directement ici. `SqlEvaluatorAssignmentPort` interroge directement les tables SQL
`evaluation_assignments` et `entretiens` lorsqu'elles sont présentes en base, et échoue fermé
(`[]`) si elles ne sont pas encore migrées (principe du moindre privilège).
"""

from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import text
from sqlmodel import Session

ACTIVE_ASSIGNMENT_STATUSES: tuple[str, ...] = ("ASSIGNEE", "EN_COURS")
CANCELLED_INTERVIEW_STATUS = "ANNULE"

_CHECK_TABLES_SQL = text(
    """
    SELECT
        to_regclass('public.evaluation_assignments') IS NOT NULL
        AND to_regclass('public.entretiens') IS NOT NULL
    """
)

_EVALUATOR_ACTIVE_CANDIDATURES_SQL = text(
    """
    SELECT DISTINCT e.candidature_id
    FROM evaluation_assignments AS ea
    INNER JOIN entretiens AS e ON e.id = ea.entretien_id
    WHERE ea.evaluator_id = :evaluator_id
      AND ea.status IN ('ASSIGNEE', 'EN_COURS')
      AND e.statut <> 'ANNULE'
    ORDER BY e.candidature_id ASC
    """
)

_EVALUATOR_ACTIVE_SINGLE_CANDIDATURE_SQL = text(
    """
    SELECT DISTINCT e.candidature_id
    FROM evaluation_assignments AS ea
    INNER JOIN entretiens AS e ON e.id = ea.entretien_id
    WHERE ea.evaluator_id = :evaluator_id
      AND e.candidature_id = :candidature_id
      AND ea.status IN ('ASSIGNEE', 'EN_COURS')
      AND e.statut <> 'ANNULE'
    ORDER BY e.candidature_id ASC
    """
)


class EvaluatorAssignmentPort(Protocol):
    """Résout les `candidature_id` activement assignées à un évaluateur opérationnel."""

    def list_active_candidature_ids_for_evaluator(
        self,
        session: Session,
        evaluator_id: int,
        *,
        candidature_id: int | None = None,
    ) -> Sequence[int]: ...


class SqlEvaluatorAssignmentPort:
    """Adaptateur SQL PostgreSQL branché sur `evaluation_assignments` + `entretiens` (BE-08)."""

    def list_active_candidature_ids_for_evaluator(
        self,
        session: Session,
        evaluator_id: int,
        *,
        candidature_id: int | None = None,
    ) -> list[int]:
        tables_ready = bool(session.connection().execute(_CHECK_TABLES_SQL).scalar())
        if not tables_ready:
            # Fail-closed tant que la migration BE-08 n'est pas présente.
            return []

        if candidature_id is not None:
            rows = session.connection().execute(
                _EVALUATOR_ACTIVE_SINGLE_CANDIDATURE_SQL,
                {"evaluator_id": evaluator_id, "candidature_id": candidature_id},
            )
        else:
            rows = session.connection().execute(
                _EVALUATOR_ACTIVE_CANDIDATURES_SQL,
                {"evaluator_id": evaluator_id},
            )
        return [int(row[0]) for row in rows if row[0] is not None]


_DEFAULT_EVALUATOR_ASSIGNMENT_PORT = SqlEvaluatorAssignmentPort()


def get_evaluator_assignment_port() -> EvaluatorAssignmentPort:
    """Dépendance FastAPI retournant le port SQL par défaut (surchargeable en test)."""
    return _DEFAULT_EVALUATOR_ASSIGNMENT_PORT
