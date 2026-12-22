"""Logique métier du module organisation : départements, évaluateurs et périmètre."""

from collections import defaultdict
from collections.abc import Sequence

from fastapi import status
from sqlalchemy import func
from sqlmodel import Session, col, select

from recrutement_api.modules.auth import (
    ASSISTANT_ALLOWED_ROLES,
    EVALUATOR_ROLES,
    INTERNAL_ROLES,
    AuthenticatedUser,
    UserRole,
)
from recrutement_api.modules.auth.service import (
    list_active_users_by_ids,
    list_active_users_by_roles,
)
from recrutement_api.modules.organisation.models import (
    Competence,
    CriteriaCatalog,
    CriteriaCategory,
    Department,
    UserCompetence,
)
from recrutement_api.modules.organisation.schemas import (
    CompetenceCreate,
    CompetenceRead,
    CriteriaCatalogRead,
    DepartmentCreate,
    DepartmentDetailRead,
    DepartmentListRead,
    DepartmentRead,
    DepartmentUpdate,
    EvaluatorListRead,
    EvaluatorRead,
    PerimetreRead,
    UserCompetenceRead,
    UserCompetencesUpdate,
)

ELIGIBLE_EVALUATOR_MIN_LEVEL = 4

# Matrice des capacités résumées pour le contexte IA (`GET /api/me/perimetre`).
ROLE_ACTIONS: dict[UserRole, tuple[str, ...]] = {
    UserRole.MANAGER: (
        "demandes.create",
        "demandes.read_own",
        "demandes.update_own",
        "candidatures.give_opinion",
        "decisions.submit_opinion",
    ),
    UserRole.DRH: (
        "demandes.read_all",
        "demandes.review",
        "offres.validate",
        "strategie.validate",
        "candidatures.read_all",
        "decisions.submit_opinion",
        "decisions.close",
        "audit.read_all",
    ),
    UserRole.RECRUTEUR: (
        "offres.write",
        "strategie.propose",
        "candidatures.manage",
        "preselection.run",
        "synthese.transmit",
        "assistant.rag_documents",
        "assistant.actions",
    ),
    UserRole.EVALUATEUR_INTERNE: (
        "entretiens.schedule",
        "evaluateurs.assign",
        "entretiens.reschedule",
        "assistant.scheduling_agent",
        "assistant.actions",
    ),
    UserRole.EVALUATEUR: (
        "disponibilites.manage_own",
        "entretiens.read_assigned",
        "evaluations.submit_own",
        "assistant.evaluator_copilot",
    ),
    UserRole.CANDIDAT: (
        "candidatures.read_own",
        "entretiens.respond_own",
        "notifications.read_own",
    ),
    UserRole.ADMIN: (
        "organisation.read_all",
        "audit.read_all",
    ),
}


class OrganisationError(Exception):
    def __init__(self, message: str, *, code: str, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class DepartmentNotFoundError(OrganisationError):
    def __init__(self, department_id: int) -> None:
        super().__init__(
            f"Département {department_id} introuvable.",
            code="DEPARTMENT_NOT_FOUND",
            status_code=status.HTTP_404_NOT_FOUND,
        )


def _require_id(entity_id: int | None, label: str) -> int:
    if entity_id is None:
        raise RuntimeError(f"Identifiant manquant après persistance de '{label}'.")
    return entity_id


def _to_department_read(department: Department) -> DepartmentRead:
    return DepartmentRead(
        id=_require_id(department.id, "department"),
        nom=department.nom,
        criteres_defaut=list(department.criteres_defaut),
        langues_defaut=list(department.langues_defaut),
        created_at=department.created_at,
    )


def _to_criteria_read(item: CriteriaCatalog) -> CriteriaCatalogRead:
    return CriteriaCatalogRead(
        id=_require_id(item.id, "criteria_catalog"),
        department_id=item.department_id,
        libelle=item.libelle,
        categorie_defaut=CriteriaCategory(item.categorie_defaut),
        description=item.description,
        created_at=item.created_at,
    )


def list_departments(
    session: Session,
    *,
    limit: int = 50,
    offset: int = 0,
) -> DepartmentListRead:
    total_stmt = select(func.count()).select_from(Department)
    total = int(session.exec(total_stmt).one())

    stmt = select(Department).order_by(col(Department.nom), col(Department.id)).limit(limit)
    stmt = stmt.offset(offset)
    departments = session.exec(stmt).all()
    return DepartmentListRead(
        items=[_to_department_read(dept) for dept in departments],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_department_detail(session: Session, department_id: int) -> DepartmentDetailRead:
    department = session.get(Department, department_id)
    if department is None:
        raise DepartmentNotFoundError(department_id)

    criteria_stmt = (
        select(CriteriaCatalog)
        .where(CriteriaCatalog.department_id == department_id)
        .order_by(col(CriteriaCatalog.libelle), col(CriteriaCatalog.id))
    )
    criteria = session.exec(criteria_stmt).all()

    base = _to_department_read(department)
    return DepartmentDetailRead(
        **base.model_dump(),
        criteria_catalog=[_to_criteria_read(item) for item in criteria],
    )


def get_department_name(session: Session, department_id: int | None) -> str | None:
    if department_id is None:
        return None
    department = session.get(Department, department_id)
    return department.nom if department is not None else None


def _load_competences_by_user(
    session: Session,
    user_ids: list[int],
    *,
    min_level: int = 1,
    competence_id: int | None = None,
) -> dict[int, list[UserCompetenceRead]]:
    if not user_ids:
        return {}

    stmt = (
        select(UserCompetence, Competence)
        .join(Competence, col(UserCompetence.competence_id) == col(Competence.id))
        .where(
            col(UserCompetence.user_id).in_(user_ids),
            col(UserCompetence.niveau) >= min_level,
        )
        .order_by(col(UserCompetence.niveau).desc(), col(Competence.libelle))
    )
    if competence_id is not None:
        stmt = stmt.where(col(UserCompetence.competence_id) == competence_id)

    grouped: dict[int, list[UserCompetenceRead]] = defaultdict(list)
    for uc, comp in session.exec(stmt).all():
        grouped[uc.user_id].append(
            UserCompetenceRead(
                competence_id=_require_id(comp.id, "competence"),
                libelle=comp.libelle,
                categorie=comp.categorie,
                niveau=uc.niveau,
            )
        )
    return grouped


def list_evaluateurs(
    session: Session,
    *,
    competence_id: int | None = None,
    niveau_min: int = ELIGIBLE_EVALUATOR_MIN_LEVEL,
    include_all: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> EvaluatorListRead:
    """Liste les évaluateurs actifs filtrés par compétence et niveau minimal (sans N+1).

    Lorsque `include_all=True` (ou `niveau_min == 0` sans `competence_id`), tous les comptes
    évaluateurs actifs de l'entreprise sont retournés même s'ils n'ont pas encore de
    compétence rattachée, permettant à l'évaluateur interne de les sélectionner immédiatement.
    """
    if (include_all or niveau_min <= 0) and competence_id is None:
        eligible_users = list_active_users_by_roles(session, list(EVALUATOR_ROLES))
        effective_comp_level = 1
    else:
        effective_level = max(1, niveau_min)
        match_stmt = select(UserCompetence.user_id).where(
            col(UserCompetence.niveau) >= effective_level
        )
        if competence_id is not None:
            match_stmt = match_stmt.where(col(UserCompetence.competence_id) == competence_id)
        candidate_user_ids = sorted(set(session.exec(match_stmt).all()))
        eligible_users = list_active_users_by_ids(
            session,
            candidate_user_ids,
            roles=list(EVALUATOR_ROLES),
        )
        effective_comp_level = effective_level

    total = len(eligible_users)
    page_users = eligible_users[offset : offset + limit]
    page_ids = [user.id for user in page_users]

    # Chargement groupé de toutes les compétences de la page sélectionnée.
    competences_map = _load_competences_by_user(
        session,
        page_ids,
        min_level=effective_comp_level,
        competence_id=competence_id,
    )

    items = [
        EvaluatorRead(
            id=user.id,
            email=user.email,
            nom=user.nom,
            prenom=user.prenom,
            role=user.role,
            department_id=user.department_id,
            competences=competences_map.get(user.id, []),
        )
        for user in page_users
    ]
    return EvaluatorListRead(items=items, total=total, limit=limit, offset=offset)


def get_user_perimetre(session: Session, user: AuthenticatedUser) -> PerimetreRead:
    """Construit le contexte de droits et compétences de l'utilisateur courant."""
    competences = _load_competences_by_user(session, [user.id], min_level=1).get(user.id, [])
    eligible_evaluateur = user.role in EVALUATOR_ROLES and any(
        comp.niveau >= ELIGIBLE_EVALUATOR_MIN_LEVEL for comp in competences
    )
    return PerimetreRead(
        user_id=user.id,
        email=user.email,
        nom=user.nom,
        prenom=user.prenom,
        role=user.role,
        department_id=user.department_id,
        department_nom=get_department_name(session, user.department_id),
        is_internal=user.role in INTERNAL_ROLES,
        can_use_assistant=user.role in ASSISTANT_ALLOWED_ROLES,
        eligible_evaluateur=eligible_evaluateur,
        allowed_actions=list(ROLE_ACTIONS.get(user.role, ())),
        competences=competences,
    )


def get_user_competence_levels(
    session: Session,
    user_ids: Sequence[int],
) -> dict[int, dict[int, int]]:
    """Retourne `{user_id: {competence_id: niveau}}` en une requête (utilisé par `entretiens`)."""
    unique_ids = sorted(set(user_ids))
    if not unique_ids:
        return {}
    rows = session.exec(
        select(UserCompetence.user_id, UserCompetence.competence_id, UserCompetence.niveau).where(
            col(UserCompetence.user_id).in_(unique_ids)
        )
    ).all()
    levels: dict[int, dict[int, int]] = {uid: {} for uid in unique_ids}
    for user_id, competence_id, niveau in rows:
        levels.setdefault(user_id, {})[competence_id] = int(niveau)
    return levels


def list_existing_competence_ids(
    session: Session,
    competence_ids: Sequence[int],
) -> set[int]:
    """Retourne le sous-ensemble des `competence_id` existant dans le référentiel."""
    unique_ids = sorted(set(competence_ids))
    if not unique_ids:
        return set()
    rows = session.exec(select(Competence.id).where(col(Competence.id).in_(unique_ids))).all()
    return {row for row in rows if row is not None}


def create_department(session: Session, payload: DepartmentCreate) -> DepartmentRead:
    existing = session.exec(
        select(Department).where(func.lower(Department.nom) == payload.nom.strip().lower())
    ).first()
    if existing is not None:
        raise OrganisationError(
            "Un département portant ce nom existe déjà.",
            code="DEPARTMENT_CONFLICT",
            status_code=status.HTTP_409_CONFLICT,
        )
    dept = Department(
        nom=payload.nom.strip(),
        langues_defaut=[lang.strip() for lang in payload.langues_defaut if lang.strip()],
        criteres_defaut=list(payload.criteres_defaut),
    )
    session.add(dept)
    session.commit()
    session.refresh(dept)
    return _to_department_read(dept)


def update_department(
    session: Session,
    department_id: int,
    payload: DepartmentUpdate,
) -> DepartmentRead:
    dept = session.get(Department, department_id)
    if dept is None:
        raise DepartmentNotFoundError(department_id)
    if payload.nom is not None:
        conflict = session.exec(
            select(Department).where(
                func.lower(Department.nom) == payload.nom.strip().lower(),
                Department.id != department_id,
            )
        ).first()
        if conflict is not None:
            raise OrganisationError(
                "Un département portant ce nom existe déjà.",
                code="DEPARTMENT_CONFLICT",
                status_code=status.HTTP_409_CONFLICT,
            )
        dept.nom = payload.nom.strip()
    if payload.langues_defaut is not None:
        dept.langues_defaut = [lang.strip() for lang in payload.langues_defaut if lang.strip()]
    if payload.criteres_defaut is not None:
        dept.criteres_defaut = list(payload.criteres_defaut)
    session.add(dept)
    session.commit()
    session.refresh(dept)
    return _to_department_read(dept)


def get_or_create_department_by_name(session: Session, nom: str) -> int:
    """Service public : résout (ou crée) un département par nom et retourne son `id`."""
    cleaned = nom.strip()
    existing = session.exec(
        select(Department).where(func.lower(Department.nom) == cleaned.lower())
    ).first()
    if existing is not None and existing.id is not None:
        return existing.id
    dept = Department(nom=cleaned, langues_defaut=["Français"], criteres_defaut=[])
    session.add(dept)
    session.flush()
    return _require_id(dept.id, "department")


def list_competences(session: Session) -> list[CompetenceRead]:
    rows = session.exec(select(Competence).order_by(col(Competence.libelle))).all()
    return [
        CompetenceRead(
            id=_require_id(item.id, "competence"),
            libelle=item.libelle,
            categorie=item.categorie,
        )
        for item in rows
    ]


def create_competence(session: Session, payload: CompetenceCreate) -> CompetenceRead:
    existing = session.exec(
        select(Competence).where(func.lower(Competence.libelle) == payload.libelle.strip().lower())
    ).first()
    if existing is not None:
        raise OrganisationError(
            "Cette compétence existe déjà dans le référentiel.",
            code="COMPETENCE_CONFLICT",
            status_code=status.HTTP_409_CONFLICT,
        )
    comp = Competence(
        libelle=payload.libelle.strip(),
        categorie=payload.categorie.strip() if payload.categorie else None,
    )
    session.add(comp)
    session.commit()
    session.refresh(comp)
    return CompetenceRead(
        id=_require_id(comp.id, "competence"),
        libelle=comp.libelle,
        categorie=comp.categorie,
    )


def replace_user_competences(
    session: Session,
    user_id: int,
    payload: UserCompetencesUpdate,
) -> list[UserCompetenceRead]:
    requested_ids = [item.competence_id for item in payload.competences]
    existing_ids = list_existing_competence_ids(session, requested_ids)
    missing = set(requested_ids) - existing_ids
    if missing:
        raise OrganisationError(
            f"Compétence(s) introuvable(s) : {sorted(missing)}",
            code="COMPETENCE_NOT_FOUND",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    old_rows = session.exec(select(UserCompetence).where(UserCompetence.user_id == user_id)).all()
    for row in old_rows:
        session.delete(row)
    session.flush()

    dedup: dict[int, int] = {item.competence_id: item.niveau for item in payload.competences}
    for comp_id, niveau in dedup.items():
        session.add(UserCompetence(user_id=user_id, competence_id=comp_id, niveau=niveau))
    session.commit()
    return _load_competences_by_user(session, [user_id], min_level=1).get(user_id, [])
