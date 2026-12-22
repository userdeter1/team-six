"""Routes HTTP du module Analytics : tableau de bord KPI & exports CSV sécurisés."""

from __future__ import annotations

import csv
import io
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlmodel import Session

from recrutement_api.core.db import SessionDep
from recrutement_api.modules.auth import AuthenticatedUser, UserRole, require_roles

router = APIRouter(prefix="/analytics", tags=["analytics"])

AnalyticsUserDep = Annotated[
    AuthenticatedUser,
    Depends(require_roles(UserRole.DRH, UserRole.ADMIN, UserRole.RECRUTEUR)),
]
AuditExportUserDep = Annotated[
    AuthenticatedUser,
    Depends(require_roles(UserRole.DRH, UserRole.ADMIN)),
]

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_csv_cell(value: object) -> str:
    """Protège contre l'injection de formules Excel/Sheets dans les exports CSV."""
    if value is None:
        return ""
    raw = str(value)
    if raw.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + raw
    return raw


class ChannelKpiItem(BaseModel):
    canal_source: str
    total: int
    preselectionnees: int
    retenues: int


class DepartmentKpiItem(BaseModel):
    department_nom: str
    demandes: int
    offres: int
    candidatures: int


class AnalyticsOverviewRead(BaseModel):
    total_demandes: int
    demandes_en_attente_drh: int
    total_offres: int
    offres_actives: int
    offres_cloturees: int
    total_candidatures: int
    total_entretiens: int
    total_evaluations: int
    candidatures_par_statut: dict[str, int]
    offres_par_statut: dict[str, int]
    par_canal: list[ChannelKpiItem]
    par_departement: list[DepartmentKpiItem]


def _query_overview(session: Session) -> AnalyticsOverviewRead:
    conn = session.connection()

    counts = (
        conn.execute(
            text(
                """
            SELECT
                (SELECT COUNT(*) FROM demandes) AS total_demandes,
                (
                    SELECT COUNT(*) FROM demandes
                    WHERE statut IN ('EN_EXAMEN_DRH', 'PRECISION_DEMANDEE')
                ) AS demandes_en_attente_drh,
                (SELECT COUNT(*) FROM offres) AS total_offres,
                (SELECT COUNT(*) FROM offres
                 WHERE statut NOT IN ('CLOTUREE_RETENUE', 'CLOTUREE_SANS_SUITE'))
                    AS offres_actives,
                (SELECT COUNT(*) FROM offres
                 WHERE statut IN ('CLOTUREE_RETENUE', 'CLOTUREE_SANS_SUITE'))
                    AS offres_cloturees,
                (SELECT COUNT(*) FROM candidatures) AS total_candidatures,
                (SELECT COUNT(*) FROM entretiens) AS total_entretiens,
                (SELECT COUNT(*) FROM evaluations) AS total_evaluations
            """
            )
        )
        .mappings()
        .one()
    )

    cand_statut_rows = (
        conn.execute(text("SELECT statut, COUNT(*) AS cnt FROM candidatures GROUP BY statut"))
        .mappings()
        .all()
    )
    offre_statut_rows = (
        conn.execute(text("SELECT statut, COUNT(*) AS cnt FROM offres GROUP BY statut"))
        .mappings()
        .all()
    )

    channel_rows = (
        conn.execute(
            text(
                """
            SELECT
                canal_source,
                COUNT(*) AS total,
                COUNT(*) FILTER (
                    WHERE statut IN (
                        'PRESELECTIONNEE', 'ENTRETIEN_PLANIFIE', 'REPROGRAMME',
                        'EVALUEE', 'EN_DECISION', 'RETENUE'
                    )
                ) AS preselectionnees,
                COUNT(*) FILTER (WHERE statut = 'RETENUE') AS retenues
            FROM candidatures
            GROUP BY canal_source
            ORDER BY total DESC
            """
            )
        )
        .mappings()
        .all()
    )

    dept_rows = (
        conn.execute(
            text(
                """
            SELECT
                d.nom AS department_nom,
                COUNT(DISTINCT dm.id) AS demandes,
                COUNT(DISTINCT o.id) AS offres,
                COUNT(DISTINCT c.id) AS candidatures
            FROM departments d
            LEFT JOIN demandes dm ON dm.department_id = d.id
            LEFT JOIN offres o ON o.demande_id = dm.id
            LEFT JOIN candidatures c ON c.offre_id = o.id
            GROUP BY d.id, d.nom
            ORDER BY candidatures DESC, offres DESC, d.nom ASC
            """
            )
        )
        .mappings()
        .all()
    )

    return AnalyticsOverviewRead(
        total_demandes=int(counts["total_demandes"] or 0),
        demandes_en_attente_drh=int(counts["demandes_en_attente_drh"] or 0),
        total_offres=int(counts["total_offres"] or 0),
        offres_actives=int(counts["offres_actives"] or 0),
        offres_cloturees=int(counts["offres_cloturees"] or 0),
        total_candidatures=int(counts["total_candidatures"] or 0),
        total_entretiens=int(counts["total_entretiens"] or 0),
        total_evaluations=int(counts["total_evaluations"] or 0),
        candidatures_par_statut={str(r["statut"]): int(r["cnt"]) for r in cand_statut_rows},
        offres_par_statut={str(r["statut"]): int(r["cnt"]) for r in offre_statut_rows},
        par_canal=[
            ChannelKpiItem(
                canal_source=str(r["canal_source"]),
                total=int(r["total"]),
                preselectionnees=int(r["preselectionnees"]),
                retenues=int(r["retenues"]),
            )
            for r in channel_rows
        ],
        par_departement=[
            DepartmentKpiItem(
                department_nom=str(r["department_nom"]),
                demandes=int(r["demandes"]),
                offres=int(r["offres"]),
                candidatures=int(r["candidatures"]),
            )
            for r in dept_rows
        ],
    )


@router.get(
    "/overview",
    response_model=AnalyticsOverviewRead,
    summary="Indicateurs clés de pilotage du recrutement (DRH / Admin / Recruteur)",
)
def get_analytics_overview(
    session: SessionDep,
    _: AnalyticsUserDep,
) -> AnalyticsOverviewRead:
    return _query_overview(session)


@router.get(
    "/export/candidatures.csv",
    summary="Export CSV UTF-8 sécurisé des candidatures (filtrable par offre)",
)
def export_candidatures_csv(
    session: SessionDep,
    _: AnalyticsUserDep,
    offre_id: Annotated[int | None, Query(ge=1)] = None,
) -> StreamingResponse:
    rows = (
        session.connection()
        .execute(
            text(
                """
            SELECT
                c.id AS candidature_id,
                c.offre_id,
                ov.intitule AS offre_intitule,
                cd.prenom,
                cd.nom,
                cd.email,
                cd.telephone,
                c.canal_source,
                c.statut,
                c.score_total,
                c.recue_le
            FROM candidatures c
            JOIN candidats cd ON cd.id = c.candidat_id
            LEFT JOIN offres o ON o.id = c.offre_id
            LEFT JOIN offre_versions ov
                ON ov.offre_id = o.id AND ov.numero = o.version_courante
            WHERE CAST(:offre_id AS bigint) IS NULL OR c.offre_id = CAST(:offre_id AS bigint)
            ORDER BY c.recue_le DESC, c.id DESC
            """
            ),
            {"offre_id": offre_id},
        )
        .mappings()
        .all()
    )

    buf = io.StringIO()
    buf.write("\ufeff")  # BOM UTF-8 pour ouverture native Excel
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(
        [
            "ID",
            "Offre ID",
            "Intitulé offre",
            "Prénom",
            "Nom",
            "Email",
            "Téléphone",
            "Canal source",
            "Statut",
            "Score total",
            "Reçue le",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                _safe_csv_cell(r["candidature_id"]),
                _safe_csv_cell(r["offre_id"]),
                _safe_csv_cell(r["offre_intitule"]),
                _safe_csv_cell(r["prenom"]),
                _safe_csv_cell(r["nom"]),
                _safe_csv_cell(r["email"]),
                _safe_csv_cell(r["telephone"]),
                _safe_csv_cell(r["canal_source"]),
                _safe_csv_cell(r["statut"]),
                _safe_csv_cell(r["score_total"]),
                _safe_csv_cell(r["recue_le"]),
            ]
        )

    return StreamingResponse(
        iter([buf.getvalue().encode("utf-8")]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="candidatures_doxa.csv"'},
    )


@router.get(
    "/export/audit.csv",
    summary="Export CSV UTF-8 du journal d'audit immuable (DRH / Admin)",
)
def export_audit_csv(
    session: SessionDep,
    _: AuditExportUserDep,
    limit: Annotated[int, Query(ge=1, le=5000)] = 1000,
) -> StreamingResponse:
    rows = (
        session.connection()
        .execute(
            text(
                """
            SELECT
                id,
                created_at,
                actor_id,
                actor_role,
                action,
                entity_type,
                entity_id,
                old_status,
                new_status,
                motif,
                via_ia
            FROM audit_logs
            ORDER BY created_at DESC, id DESC
            LIMIT :limit
            """
            ),
            {"limit": limit},
        )
        .mappings()
        .all()
    )

    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(
        [
            "ID",
            "Date UTC",
            "Acteur ID",
            "Rôle",
            "Action",
            "Entité",
            "Entité ID",
            "Ancien statut",
            "Nouveau statut",
            "Motif",
            "Via IA",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                _safe_csv_cell(r["id"]),
                _safe_csv_cell(r["created_at"]),
                _safe_csv_cell(r["actor_id"]),
                _safe_csv_cell(r["actor_role"]),
                _safe_csv_cell(r["action"]),
                _safe_csv_cell(r["entity_type"]),
                _safe_csv_cell(r["entity_id"]),
                _safe_csv_cell(r["old_status"]),
                _safe_csv_cell(r["new_status"]),
                _safe_csv_cell(r["motif"]),
                _safe_csv_cell(r["via_ia"]),
            ]
        )

    return StreamingResponse(
        iter([buf.getvalue().encode("utf-8")]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="audit_logs_doxa.csv"'},
    )
