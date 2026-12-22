"""Logique métier du module offres & stratégie de diffusion (Étapes 3 & 4).

Règles métier appliquées côté serveur :
- RG-10 : création d'une offre uniquement depuis une demande validée (`OFFRE_EN_PREPARATION`)
  en référençant explicitement sa `fiche_version_id` verrouillée.
- RG-12 : validation DRH de la stratégie de diffusion avant ouverture (`OUVERTE_PRESELECTION`)
  ou renvoi en `REVISION_STRATEGIE_DEMANDEE` avec `motif_revision` obligatoire.
- RG-13 : toute modification d'une offre crée une nouvelle `offre_version` (`v2`…) avec
  `motif_modification` obligatoire sans jamais écraser `v1`.
- Validation conditionnelle `CABINET_SPECIALISE` : si ce canal est inclus, `cabinet_id` ou
  `cabinet_nom_ou_type`, `motif_penurie` et `delai_budget_indicatif` sont obligatoires (422).
- RG-30 : chaque transition d'état écrit une entrée atomique dans `audit_logs`.
- RG-31 : contrôle RBAC/ABAC strict côté serveur (403 rôle non autorisé, 404 hors périmètre).
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import column, exists, func, nulls_last, or_
from sqlmodel import Session, col, select

from recrutement_api.core.config import get_settings
from recrutement_api.modules.audit import AuditActor, record_audit_event
from recrutement_api.modules.auth import AuthenticatedUser, UserRole
from recrutement_api.modules.candidatures import CanalSource, get_channel_candidature_stats
from recrutement_api.modules.demandes import (
    DemandeDetailRead,
    DemandeStatus,
    FicheVersionRead,
    ModeVerification,
    filter_non_refused_demande_ids,
    get_demande_snapshot,
    get_fiche_version_criteres,
    get_fiche_version_intitule,
    list_demande_ids_by_department,
    list_manager_demande_ids,
    map_demande_departments,
)
from recrutement_api.modules.offres.errors import (
    OffreConflictError,
    OffreForbiddenError,
    OffreNotFoundError,
    OffreValidationError,
)
from recrutement_api.modules.offres.models import (
    CLOSED_OFFRE_STATUSES,
    OPEN_OFFRE_STATUSES,
    Cabinet,
    CanalDiffusion,
    DiffusionStrategy,
    Offre,
    OffreStatus,
    OffreVersion,
    StrategieStatus,
    TypePieceRequise,
    utcnow,
)
from recrutement_api.modules.offres.schemas import (
    CabinetListRead,
    CabinetRead,
    CanalHistoriqueItem,
    CanauxHistoriqueRead,
    DiffusionStrategyCreate,
    DiffusionStrategyRead,
    OffreCreate,
    OffreCritereRead,
    OffreCriteresRead,
    OffreDetailRead,
    OffreListRead,
    OffreSummaryRead,
    OffreVersionCreate,
    OffreVersionRead,
    StrategieValidationDecision,
    ValiderStrategieRequest,
)

TWO_PLACES = Decimal("0.01")
HUNDRED = Decimal("100.00")

STATUT_LABELS: dict[OffreStatus, str] = {
    OffreStatus.OFFRE_EN_PREPARATION: "Offre en préparation",
    OffreStatus.STRATEGIE_A_VALIDER: "Stratégie de diffusion à valider (DRH)",
    OffreStatus.REVISION_STRATEGIE_DEMANDEE: "Révision de stratégie demandée",
    OffreStatus.OUVERTE_PRESELECTION: "Ouverte — présélection",
    OffreStatus.EN_EVALUATION: "En évaluation",
    OffreStatus.EN_SYNTHESE: "En synthèse",
    OffreStatus.EN_DECISION_FINALE: "En décision finale",
    OffreStatus.DESACCORD_A_ARBITRER: "Désaccord à arbitrer (DRH)",
    OffreStatus.CLOTUREE_RETENUE: "Clôturée — candidat retenu",
    OffreStatus.CLOTUREE_SANS_SUITE: "Clôturée sans suite",
}

OFFRE_READ_ROLES: frozenset[UserRole] = frozenset(
    {
        UserRole.RECRUTEUR,
        UserRole.DRH,
        UserRole.MANAGER,
        UserRole.EVALUATEUR_INTERNE,
        UserRole.ADMIN,
    }
)

OFFRE_CRITERES_READ_ROLES: frozenset[UserRole] = frozenset(
    {
        UserRole.RECRUTEUR,
        UserRole.DRH,
        UserRole.MANAGER,
        UserRole.EVALUATEUR_INTERNE,
        UserRole.EVALUATEUR,
        UserRole.ADMIN,
    }
)

CHANNEL_TO_CANDIDATURE_SOURCE: dict[CanalDiffusion, CanalSource] = {
    CanalDiffusion.DIFFUSION_INTERNE: CanalSource.INTERNE,
    CanalDiffusion.PLATEFORME_EMPLOI: CanalSource.PLATEFORME,
    CanalDiffusion.RESEAUX_PROFESSIONNELS: CanalSource.RESEAU_PRO,
    CanalDiffusion.CABINET_SPECIALISE: CanalSource.CABINET,
}

STRATEGY_PROPOSABLE_STATUSES: frozenset[str] = frozenset(
    {
        OffreStatus.OFFRE_EN_PREPARATION.value,
        OffreStatus.REVISION_STRATEGIE_DEMANDEE.value,
    }
)


def _require_id(entity_id: int | None, label: str) -> int:
    if entity_id is None:
        raise RuntimeError(f"Identifiant manquant après persistance de '{label}'.")
    return entity_id


def _build_public_apply_url(offre_id: int) -> str:
    base = get_settings().app_public_base_url.rstrip("/")
    return f"{base}/carrieres/{offre_id}"


def _audit_actor(user: AuthenticatedUser) -> AuditActor:
    return AuditActor(user_id=user.id, role=user.role.value, email=user.email)


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def validate_strategy_payload(payload: DiffusionStrategyCreate) -> None:
    """Valide les règles métier de la stratégie de diffusion, dont le bloc `CABINET_SPECIALISE`."""
    uses_cabinet = CanalDiffusion.CABINET_SPECIALISE in payload.canaux
    cabinet_nom = _clean_optional_text(payload.cabinet_nom_ou_type)
    motif_penurie = _clean_optional_text(payload.motif_penurie)
    delai_budget = _clean_optional_text(payload.delai_budget_indicatif)

    if uses_cabinet:
        if payload.cabinet_id is None and cabinet_nom is None:
            raise OffreValidationError(
                "Lorsque 'CABINET_SPECIALISE' est sélectionné, 'cabinet_id' ou "
                "'cabinet_nom_ou_type' est obligatoire.",
                code="CABINET_INFO_REQUIRED",
                field="cabinet_nom_ou_type",
            )
        if motif_penurie is None:
            raise OffreValidationError(
                "Lorsque 'CABINET_SPECIALISE' est sélectionné, 'motif_penurie' est obligatoire.",
                code="MOTIF_PENURIE_REQUIRED",
                field="motif_penurie",
            )
        if delai_budget is None:
            raise OffreValidationError(
                "Lorsque 'CABINET_SPECIALISE' est sélectionné, "
                "'delai_budget_indicatif' est obligatoire.",
                code="DELAI_BUDGET_REQUIRED",
                field="delai_budget_indicatif",
            )
    elif payload.cabinet_id is not None:
        raise OffreValidationError(
            "Impossible de renseigner 'cabinet_id' sans inclure 'CABINET_SPECIALISE' dans canaux.",
            code="CABINET_CHANNEL_NOT_SELECTED",
            field="cabinet_id",
        )


def _resolve_locked_fiche_version(
    demande: DemandeDetailRead,
    requested_fiche_version_id: int | None,
) -> FicheVersionRead:
    """Résout et valide que la `fiche_version_id` appartient à la demande et est verrouillée."""
    versions_by_id = {v.id: v for v in demande.versions}
    if requested_fiche_version_id is not None:
        target = versions_by_id.get(requested_fiche_version_id)
        if target is None:
            raise OffreValidationError(
                f"La fiche_version_id {requested_fiche_version_id} n'appartient pas "
                f"à la demande {demande.id}.",
                code="FICHE_VERSION_MISMATCH",
                field="fiche_version_id",
            )
    else:
        target = next(
            (v for v in demande.versions if v.numero == demande.version_courante),
            None,
        )
        if target is None:
            raise OffreConflictError(
                f"Aucune version courante trouvée pour la demande {demande.id}.",
                code="FICHE_VERSION_MISSING",
            )

    if target.locked_at is None:
        raise OffreConflictError(
            f"La fiche_version {target.id} doit être figée (validée par la DRH) "
            "avant de créer ou mettre à jour une offre (RG-10).",
            code="RG_10_FICHE_VERSION_NOT_LOCKED",
            field="fiche_version_id",
        )
    return target


def _to_version_read(version: OffreVersion) -> OffreVersionRead:
    return OffreVersionRead(
        id=_require_id(version.id, "offre_version"),
        offre_id=version.offre_id,
        numero=version.numero,
        fiche_version_id=version.fiche_version_id,
        intitule=version.intitule,
        missions=version.missions,
        lieu=version.lieu,
        qualifications=version.qualifications,
        conditions=version.conditions,
        pieces_requises=[TypePieceRequise(piece) for piece in version.pieces_requises],
        motif_modification=version.motif_modification,
        author_id=version.author_id,
        created_at=version.created_at,
    )


def _to_strategy_read(strategy: DiffusionStrategy) -> DiffusionStrategyRead:
    return DiffusionStrategyRead(
        id=_require_id(strategy.id, "diffusion_strategy"),
        offre_id=strategy.offre_id,
        canaux=[CanalDiffusion(canal) for canal in strategy.canaux],
        justification=strategy.justification,
        cabinet_id=strategy.cabinet_id,
        cabinet_nom_ou_type=strategy.cabinet_nom_ou_type,
        motif_penurie=strategy.motif_penurie,
        delai_budget_indicatif=strategy.delai_budget_indicatif,
        statut=StrategieStatus(strategy.statut),
        motif_revision=strategy.motif_revision,
        proposee_par=strategy.proposee_par,
        validee_par=strategy.validee_par,
        validee_le=strategy.validee_le,
        created_at=strategy.created_at,
    )


def _to_cabinet_read(cabinet: Cabinet) -> CabinetRead:
    return CabinetRead(
        id=_require_id(cabinet.id, "cabinet"),
        nom=cabinet.nom,
        wilaya=cabinet.wilaya,
        specialites=list(cabinet.specialites),
        contact_email=cabinet.contact_email,
        missions_realisees=cabinet.missions_realisees,
        taux_reussite=(
            Decimal(cabinet.taux_reussite).quantize(TWO_PLACES)
            if cabinet.taux_reussite is not None
            else None
        ),
    )


def _load_offre_detail(session: Session, offre: Offre) -> OffreDetailRead:
    offre_id = _require_id(offre.id, "offre")
    versions = list(
        session.exec(
            select(OffreVersion)
            .where(OffreVersion.offre_id == offre_id)
            .order_by(col(OffreVersion.numero).asc())
        ).all()
    )
    if not versions:
        raise RuntimeError(f"Aucune version persistée pour l'offre {offre_id}.")

    versions_read = [_to_version_read(v) for v in versions]
    current_version = next(
        (v for v in versions_read if v.numero == offre.version_courante),
        versions_read[-1],
    )

    strategies = list(
        session.exec(
            select(DiffusionStrategy)
            .where(DiffusionStrategy.offre_id == offre_id)
            .order_by(col(DiffusionStrategy.created_at).asc(), col(DiffusionStrategy.id).asc())
        ).all()
    )
    strategies_read = [_to_strategy_read(s) for s in strategies]
    current_strategy = strategies_read[-1] if strategies_read else None

    dept_map = map_demande_departments(session, [offre.demande_id])
    statut = OffreStatus(offre.statut)
    return OffreDetailRead(
        id=offre_id,
        demande_id=offre.demande_id,
        department_id=dept_map.get(offre.demande_id),
        recruteur_id=offre.recruteur_id,
        fiche_version_id=offre.fiche_version_id,
        statut=statut,
        statut_libelle=STATUT_LABELS[statut],
        version_courante=offre.version_courante,
        public_apply_url=_build_public_apply_url(offre_id),
        created_at=offre.created_at,
        current_version=current_version,
        versions=versions_read,
        strategie_courante=current_strategy,
        strategies=strategies_read,
    )


def _get_offre_for_read(
    session: Session,
    user: AuthenticatedUser,
    offre_id: int,
    *,
    allowed_roles: frozenset[UserRole] = OFFRE_READ_ROLES,
) -> Offre:
    if user.role not in allowed_roles:
        raise OffreForbiddenError(
            "Votre rôle ne permet pas de consulter cette offre.",
            code="ROLE_FORBIDDEN",
        )
    offre = session.get(Offre, offre_id)
    if offre is None:
        raise OffreNotFoundError(f"Offre {offre_id} introuvable.")
    if user.role == UserRole.RECRUTEUR and offre.recruteur_id != user.id:
        # RG-31 : objet hors périmètre -> 404.
        raise OffreNotFoundError(f"Offre {offre_id} introuvable.")
    if user.role == UserRole.MANAGER:
        manager_demande_ids = set(list_manager_demande_ids(session, user.id))
        if offre.demande_id not in manager_demande_ids:
            raise OffreNotFoundError(f"Offre {offre_id} introuvable.")
    return offre


def _get_offre_locked_for_recruteur(
    session: Session,
    user: AuthenticatedUser,
    offre_id: int,
) -> Offre:
    if user.role != UserRole.RECRUTEUR:
        raise OffreForbiddenError(
            "Seul le recruteur peut effectuer cette opération sur l'offre.",
            code="RECRUTEUR_ROLE_REQUIRED",
        )
    offre = session.exec(select(Offre).where(Offre.id == offre_id).with_for_update()).first()
    if offre is None or offre.recruteur_id != user.id:
        raise OffreNotFoundError(f"Offre {offre_id} introuvable.")
    return offre


def create_offre(
    session: Session,
    user: AuthenticatedUser,
    demande_id: int,
    payload: OffreCreate,
) -> OffreDetailRead:
    """Crée une offre interne (`v1`) rattachée à une demande validée et sa `fiche_version_id`."""
    if user.role != UserRole.RECRUTEUR:
        raise OffreForbiddenError(
            "Seul un recruteur peut rédiger une offre d'emploi interne.",
            code="RECRUTEUR_ROLE_REQUIRED",
        )

    demande = get_demande_snapshot(session, demande_id)
    if demande is None:
        raise OffreNotFoundError(f"Demande {demande_id} introuvable.", code="DEMANDE_NOT_FOUND")

    if demande.statut != DemandeStatus.OFFRE_EN_PREPARATION:
        raise OffreConflictError(
            f"Impossible de créer une offre sur une demande en statut '{demande.statut.value}' "
            "(seule une demande validée en 'OFFRE_EN_PREPARATION' est autorisée — RG-10).",
            code="RG_10_DEMANDE_NOT_VALIDATED",
        )

    fiche_version = _resolve_locked_fiche_version(demande, payload.fiche_version_id)
    now = utcnow()

    try:
        offre = Offre(
            demande_id=demande_id,
            recruteur_id=user.id,
            fiche_version_id=fiche_version.id,
            statut=OffreStatus.OFFRE_EN_PREPARATION.value,
            version_courante=1,
            created_at=now,
        )
        session.add(offre)
        session.flush()
        offre_id = _require_id(offre.id, "offre")

        version = OffreVersion(
            offre_id=offre_id,
            numero=1,
            fiche_version_id=fiche_version.id,
            intitule=payload.intitule,
            missions=payload.missions,
            lieu=payload.lieu,
            qualifications=payload.qualifications,
            conditions=payload.conditions,
            pieces_requises=[piece.value for piece in payload.pieces_requises],
            motif_modification=None,
            author_id=user.id,
            created_at=now,
        )
        session.add(version)
        session.flush()
        version_id = _require_id(version.id, "offre_version")

        record_audit_event(
            session,
            action="offre.creer",
            entity_type="offre",
            entity_id=offre_id,
            actor=_audit_actor(user),
            old_status=None,
            new_status=OffreStatus.OFFRE_EN_PREPARATION.value,
            demande_id=demande_id,
            offre_id=offre_id,
            fiche_version_id=fiche_version.id,
            metadata={
                "offre_version_id": version_id,
                "numero_version": 1,
                "pieces_requises": [piece.value for piece in payload.pieces_requises],
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return _load_offre_detail(session, offre)


def list_offres(
    session: Session,
    user: AuthenticatedUser,
    *,
    statut: OffreStatus | None = None,
    demande_id: int | None = None,
    recruteur_id: int | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> OffreListRead:
    """Retourne la liste paginée des offres dans le périmètre et les compteurs par statut."""
    if user.role not in OFFRE_READ_ROLES:
        raise OffreForbiddenError(
            "Votre rôle ne permet pas de lister les offres.",
            code="ROLE_FORBIDDEN",
        )

    base_conditions: list[Any] = []
    if user.role == UserRole.RECRUTEUR:
        base_conditions.append(col(Offre.recruteur_id) == user.id)
    elif user.role == UserRole.MANAGER:
        manager_demande_ids = list_manager_demande_ids(session, user.id)
        if not manager_demande_ids:
            return OffreListRead(
                items=[],
                total=0,
                limit=limit,
                offset=offset,
                counts_by_status={s.value: 0 for s in OffreStatus},
            )
        base_conditions.append(col(Offre.demande_id).in_(manager_demande_ids))
    elif recruteur_id is not None:
        base_conditions.append(col(Offre.recruteur_id) == recruteur_id)

    if demande_id is not None:
        base_conditions.append(col(Offre.demande_id) == demande_id)

    cleaned_q = _clean_optional_text(q)
    if cleaned_q is not None:
        pattern = f"%{cleaned_q}%"
        search_exists = exists(
            select(OffreVersion.id).where(
                OffreVersion.offre_id == Offre.id,
                OffreVersion.numero == Offre.version_courante,
                or_(
                    col(OffreVersion.intitule).ilike(pattern),
                    col(OffreVersion.lieu).ilike(pattern),
                ),
            )
        )
        base_conditions.append(search_exists)

    # Compteurs par statut sur tout le périmètre (avant filtrage sur un statut unique).
    counts_by_status: dict[str, int] = {s.value: 0 for s in OffreStatus}
    grouped_rows = session.exec(
        select(Offre.statut, func.count()).where(*base_conditions).group_by(Offre.statut)
    ).all()
    for row_statut, row_count in grouped_rows:
        counts_by_status[row_statut] = int(row_count)

    list_conditions = list(base_conditions)
    if statut is not None:
        list_conditions.append(col(Offre.statut) == statut.value)

    total = int(session.exec(select(func.count()).select_from(Offre).where(*list_conditions)).one())
    offres = list(
        session.exec(
            select(Offre)
            .where(*list_conditions)
            .order_by(col(Offre.created_at).desc(), col(Offre.id).desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )

    offre_ids = [_require_id(o.id, "offre") for o in offres]
    demande_ids = list({o.demande_id for o in offres})

    dept_map = map_demande_departments(session, demande_ids)

    version_meta: dict[tuple[int, int], tuple[str, str]] = {}
    if offre_ids:
        versions = session.exec(
            select(OffreVersion).where(col(OffreVersion.offre_id).in_(offre_ids))
        ).all()
        for version in versions:
            version_meta[(version.offre_id, version.numero)] = (version.intitule, version.lieu)

    latest_strategy_by_offre: dict[int, DiffusionStrategy] = {}
    if offre_ids:
        strategies = session.exec(
            select(DiffusionStrategy)
            .where(col(DiffusionStrategy.offre_id).in_(offre_ids))
            .order_by(col(DiffusionStrategy.created_at).asc(), col(DiffusionStrategy.id).asc())
        ).all()
        for strategy in strategies:
            latest_strategy_by_offre[strategy.offre_id] = strategy

    items: list[OffreSummaryRead] = []
    for offre in offres:
        oid = _require_id(offre.id, "offre")
        offre_statut = OffreStatus(offre.statut)
        intitule, lieu = version_meta.get((oid, offre.version_courante), ("", ""))
        latest_strat = latest_strategy_by_offre.get(oid)
        items.append(
            OffreSummaryRead(
                id=oid,
                demande_id=offre.demande_id,
                department_id=dept_map.get(offre.demande_id),
                recruteur_id=offre.recruteur_id,
                fiche_version_id=offre.fiche_version_id,
                statut=offre_statut,
                statut_libelle=STATUT_LABELS[offre_statut],
                version_courante=offre.version_courante,
                intitule_courant=intitule,
                lieu_courant=lieu,
                canaux_courants=(
                    [CanalDiffusion(c) for c in latest_strat.canaux] if latest_strat else []
                ),
                strategie_statut=(StrategieStatus(latest_strat.statut) if latest_strat else None),
                public_apply_url=_build_public_apply_url(oid),
                created_at=offre.created_at,
            )
        )

    return OffreListRead(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        counts_by_status=counts_by_status,
    )


def get_offre_detail(
    session: Session,
    user: AuthenticatedUser,
    offre_id: int,
) -> OffreDetailRead:
    offre = _get_offre_for_read(session, user, offre_id)
    return _load_offre_detail(session, offre)


def create_offre_version(
    session: Session,
    user: AuthenticatedUser,
    offre_id: int,
    payload: OffreVersionCreate,
) -> OffreDetailRead:
    """Crée une nouvelle version immuable `v2`, `v3`… sans jamais écraser `v1` (RG-13)."""
    try:
        offre = _get_offre_locked_for_recruteur(session, user, offre_id)
        current_statut = OffreStatus(offre.statut)
        if current_statut in CLOSED_OFFRE_STATUSES:
            raise OffreConflictError(
                f"Impossible de modifier une offre clôturée ('{current_statut.value}').",
                code="OFFRE_CLOSED",
            )

        target_fiche_version_id = offre.fiche_version_id
        if (
            payload.fiche_version_id is not None
            and payload.fiche_version_id != offre.fiche_version_id
        ):
            demande = get_demande_snapshot(session, offre.demande_id)
            if demande is None:
                raise OffreNotFoundError(
                    f"Demande {offre.demande_id} introuvable.", code="DEMANDE_NOT_FOUND"
                )
            resolved_fiche = _resolve_locked_fiche_version(demande, payload.fiche_version_id)
            target_fiche_version_id = resolved_fiche.id

        previous_numero = offre.version_courante
        next_numero = previous_numero + 1
        now = utcnow()

        new_version = OffreVersion(
            offre_id=offre_id,
            numero=next_numero,
            fiche_version_id=target_fiche_version_id,
            intitule=payload.intitule,
            missions=payload.missions,
            lieu=payload.lieu,
            qualifications=payload.qualifications,
            conditions=payload.conditions,
            pieces_requises=[piece.value for piece in payload.pieces_requises],
            motif_modification=payload.motif_modification,
            author_id=user.id,
            created_at=now,
        )
        session.add(new_version)
        session.flush()
        new_version_id = _require_id(new_version.id, "offre_version")

        offre.version_courante = next_numero
        offre.fiche_version_id = target_fiche_version_id
        session.add(offre)
        session.flush()

        record_audit_event(
            session,
            action="offre.nouvelle_version",
            entity_type="offre_version",
            entity_id=new_version_id,
            actor=_audit_actor(user),
            old_status=offre.statut,
            new_status=offre.statut,
            motif=payload.motif_modification,
            demande_id=offre.demande_id,
            offre_id=offre_id,
            fiche_version_id=target_fiche_version_id,
            metadata={
                "ancienne_version": previous_numero,
                "nouvelle_version": next_numero,
                "offre_ouverte": current_statut in OPEN_OFFRE_STATUSES,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return _load_offre_detail(session, offre)


def get_offre_criteres(
    session: Session,
    user: AuthenticatedUser,
    offre_id: int,
    *,
    evaluable: bool | None = None,
) -> OffreCriteresRead:
    """Expose les critères pondérés de la `fiche_version_id` de l'offre (A5 & A7)."""
    offre = _get_offre_for_read(
        session,
        user,
        offre_id,
        allowed_roles=OFFRE_CRITERES_READ_ROLES,
    )
    criteres = get_fiche_version_criteres(
        session,
        offre.fiche_version_id,
        evaluable=evaluable,
    )
    items = [
        OffreCritereRead(
            id=crit.id,
            fiche_version_id=crit.fiche_version_id,
            libelle=crit.libelle,
            competence_id=crit.competence_id,
            categorie=crit.categorie,
            rang=crit.rang,
            poids=crit.poids,
            mode_verification=crit.mode_verification,
            evaluable_en_entretien=crit.mode_verification != ModeVerification.CV,
            description=crit.description,
        )
        for crit in criteres
    ]
    return OffreCriteresRead(
        offre_id=_require_id(offre.id, "offre"),
        demande_id=offre.demande_id,
        fiche_version_id=offre.fiche_version_id,
        offre_version_courante=offre.version_courante,
        evaluable_filter=evaluable,
        total=len(items),
        criteres=items,
    )


def propose_diffusion_strategy(
    session: Session,
    user: AuthenticatedUser,
    offre_id: int,
    payload: DiffusionStrategyCreate,
) -> OffreDetailRead:
    """Propose ou ajuste une stratégie de diffusion et passe l'offre en `STRATEGIE_A_VALIDER`."""
    if user.role != UserRole.RECRUTEUR:
        raise OffreForbiddenError(
            "Seul le recruteur peut proposer une stratégie de diffusion.",
            code="RECRUTEUR_ROLE_REQUIRED",
        )

    validate_strategy_payload(payload)

    uses_cabinet = CanalDiffusion.CABINET_SPECIALISE in payload.canaux
    cabinet_nom_ou_type = _clean_optional_text(payload.cabinet_nom_ou_type)
    motif_penurie = _clean_optional_text(payload.motif_penurie)
    delai_budget = _clean_optional_text(payload.delai_budget_indicatif)

    if payload.cabinet_id is not None:
        cabinet = session.get(Cabinet, payload.cabinet_id)
        if cabinet is None:
            raise OffreValidationError(
                f"Cabinet spécialisé {payload.cabinet_id} introuvable.",
                code="CABINET_NOT_FOUND",
                field="cabinet_id",
            )
        if cabinet_nom_ou_type is None:
            cabinet_nom_ou_type = cabinet.nom

    try:
        offre = _get_offre_locked_for_recruteur(session, user, offre_id)
        if offre.statut not in STRATEGY_PROPOSABLE_STATUSES:
            raise OffreConflictError(
                f"Impossible de proposer une stratégie lorsque l'offre est en statut "
                f"'{offre.statut}'.",
                code="INVALID_OFFRE_TRANSITION",
            )

        now = utcnow()
        old_status = offre.statut
        strategy = DiffusionStrategy(
            offre_id=offre_id,
            canaux=[canal.value for canal in payload.canaux],
            justification=payload.justification,
            cabinet_id=payload.cabinet_id if uses_cabinet else None,
            cabinet_nom_ou_type=cabinet_nom_ou_type if uses_cabinet else None,
            motif_penurie=motif_penurie if uses_cabinet else None,
            delai_budget_indicatif=delai_budget if uses_cabinet else None,
            statut=StrategieStatus.PROPOSEE.value,
            motif_revision=None,
            proposee_par=user.id,
            validee_par=None,
            validee_le=None,
            created_at=now,
        )
        session.add(strategy)
        session.flush()
        strategy_id = _require_id(strategy.id, "diffusion_strategy")

        offre.statut = OffreStatus.STRATEGIE_A_VALIDER.value
        session.add(offre)
        session.flush()

        record_audit_event(
            session,
            action="offre.strategie.proposer",
            entity_type="diffusion_strategy",
            entity_id=strategy_id,
            actor=_audit_actor(user),
            old_status=old_status,
            new_status=offre.statut,
            demande_id=offre.demande_id,
            offre_id=offre_id,
            fiche_version_id=offre.fiche_version_id,
            metadata={
                "canaux": [canal.value for canal in payload.canaux],
                "use_cabinet": uses_cabinet,
                "cabinet_id": strategy.cabinet_id,
                "cabinet_nom_ou_type": strategy.cabinet_nom_ou_type,
                "reprise_apres_revision": old_status
                == OffreStatus.REVISION_STRATEGIE_DEMANDEE.value,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return _load_offre_detail(session, offre)


def valider_diffusion_strategy(
    session: Session,
    user: AuthenticatedUser,
    offre_id: int,
    payload: ValiderStrategieRequest,
) -> OffreDetailRead:
    """Validation DRH : passe à `OUVERTE_PRESELECTION` ou `REVISION_STRATEGIE_DEMANDEE`."""
    if user.role != UserRole.DRH:
        raise OffreForbiddenError(
            "Seule la DRH peut valider ou renvoyer en révision une stratégie de diffusion (RG-12).",
            code="RG_12_DRH_REQUIRED",
        )

    cleaned_motif = _clean_optional_text(payload.motif_revision)
    if payload.decision == StrategieValidationDecision.REVISION_STRATEGIE_DEMANDEE and (
        cleaned_motif is None or len(cleaned_motif) < 3
    ):
        raise OffreValidationError(
            "Un motif de révision explicite (au moins 3 caractères) est obligatoire pour "
            "renvoyer la stratégie en 'REVISION_STRATEGIE_DEMANDEE'.",
            code="MOTIF_REVISION_REQUIRED",
            field="motif_revision",
        )

    try:
        offre = session.exec(select(Offre).where(Offre.id == offre_id).with_for_update()).first()
        if offre is None:
            raise OffreNotFoundError(f"Offre {offre_id} introuvable.")

        if offre.statut != OffreStatus.STRATEGIE_A_VALIDER.value:
            raise OffreConflictError(
                f"Impossible de valider une stratégie lorsque l'offre est en statut "
                f"'{offre.statut}'.",
                code="INVALID_OFFRE_TRANSITION",
            )

        strategy = session.exec(
            select(DiffusionStrategy)
            .where(DiffusionStrategy.offre_id == offre_id)
            .order_by(col(DiffusionStrategy.id).desc())
            .with_for_update()
        ).first()
        if strategy is None or strategy.statut != StrategieStatus.PROPOSEE.value:
            raise OffreConflictError(
                "Aucune stratégie en attente de validation n'a été trouvée pour cette offre.",
                code="NO_PENDING_STRATEGY",
            )

        strategy_id = _require_id(strategy.id, "diffusion_strategy")
        now = utcnow()
        old_status = offre.statut

        if payload.decision == StrategieValidationDecision.VALIDER:
            strategy.statut = StrategieStatus.VALIDEE.value
            strategy.motif_revision = None
            strategy.validee_par = user.id
            strategy.validee_le = now
            offre.statut = OffreStatus.OUVERTE_PRESELECTION.value
            action = "offre.strategie.valider"
            audit_motif = cleaned_motif
        else:
            strategy.statut = StrategieStatus.REVISION_STRATEGIE_DEMANDEE.value
            strategy.motif_revision = cleaned_motif
            strategy.validee_par = user.id
            strategy.validee_le = now
            offre.statut = OffreStatus.REVISION_STRATEGIE_DEMANDEE.value
            action = "offre.strategie.demander_revision"
            audit_motif = cleaned_motif

        session.add(strategy)
        session.add(offre)
        session.flush()

        record_audit_event(
            session,
            action=action,
            entity_type="diffusion_strategy",
            entity_id=strategy_id,
            actor=_audit_actor(user),
            old_status=old_status,
            new_status=offre.statut,
            motif=audit_motif,
            demande_id=offre.demande_id,
            offre_id=offre_id,
            fiche_version_id=offre.fiche_version_id,
            metadata={
                "canaux": list(strategy.canaux),
                "cabinet_id": strategy.cabinet_id,
                "decision": payload.decision.value,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return _load_offre_detail(session, offre)


def list_cabinets(
    session: Session,
    user: AuthenticatedUser,
    *,
    specialite: str | None = None,
    wilaya: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> CabinetListRead:
    """Liste paginée et classée des cabinets spécialisés filtrés par spécialité et wilaya (A3)."""
    if user.role not in OFFRE_READ_ROLES:
        raise OffreForbiddenError(
            "Votre rôle ne permet pas de consulter le référentiel des cabinets.",
            code="ROLE_FORBIDDEN",
        )

    conditions: list[Any] = []
    cleaned_spec = _clean_optional_text(specialite)
    if cleaned_spec is not None:
        spec_pattern = f"%{cleaned_spec}%"
        spec_alias = func.unnest(Cabinet.specialites).alias("spec")
        conditions.append(
            exists(select(1).select_from(spec_alias).where(column("spec").ilike(spec_pattern)))
        )

    cleaned_wilaya = _clean_optional_text(wilaya)
    if cleaned_wilaya is not None:
        conditions.append(col(Cabinet.wilaya).ilike(f"%{cleaned_wilaya}%"))

    total = int(session.exec(select(func.count()).select_from(Cabinet).where(*conditions)).one())
    rows = session.exec(
        select(Cabinet)
        .where(*conditions)
        .order_by(
            nulls_last(col(Cabinet.taux_reussite).desc()),
            col(Cabinet.missions_realisees).desc(),
            col(Cabinet.nom).asc(),
        )
        .offset(offset)
        .limit(limit)
    ).all()

    return CabinetListRead(
        items=[_to_cabinet_read(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def _compute_rate(numerator: int, denominator: int) -> Decimal | None:
    if denominator <= 0:
        return None
    raw = (Decimal(numerator) * HUNDRED) / Decimal(denominator)
    return raw.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def get_canaux_historique(
    session: Session,
    user: AuthenticatedUser,
    *,
    department_id: int | None = None,
) -> CanauxHistoriqueRead:
    """Statistiques historiques par canal (stratégies & efficacité candidatures, utilisé par A3)."""
    if user.role not in OFFRE_READ_ROLES:
        raise OffreForbiddenError(
            "Votre rôle ne permet pas de consulter l'historique des canaux.",
            code="ROLE_FORBIDDEN",
        )

    offre_stmt = select(Offre.id)
    if department_id is not None:
        demande_ids = list_demande_ids_by_department(session, department_id)
        if not demande_ids:
            return CanauxHistoriqueRead(
                department_id=department_id,
                total_offres=0,
                total_strategies=0,
                items=[
                    CanalHistoriqueItem(
                        canal=canal,
                        nb_strategies_proposees=0,
                        nb_strategies_validees=0,
                        nb_revisions_demandees=0,
                        nb_candidatures=0,
                        nb_preselectionnees=0,
                        nb_retenues=0,
                        taux_preselection=None,
                        taux_embauche=None,
                    )
                    for canal in CanalDiffusion
                ],
            )
        offre_stmt = offre_stmt.where(col(Offre.demande_id).in_(demande_ids))

    offre_ids = [oid for oid in session.exec(offre_stmt).all() if oid is not None]

    strategies: list[DiffusionStrategy] = []
    if offre_ids:
        strategies = list(
            session.exec(
                select(DiffusionStrategy).where(col(DiffusionStrategy.offre_id).in_(offre_ids))
            ).all()
        )

    strat_counts: dict[CanalDiffusion, list[int]] = defaultdict(lambda: [0, 0, 0])
    for strategy in strategies:
        for raw_canal in strategy.canaux:
            canal = CanalDiffusion(raw_canal)
            counters = strat_counts[canal]
            counters[0] += 1
            if strategy.statut == StrategieStatus.VALIDEE.value:
                counters[1] += 1
            elif strategy.statut == StrategieStatus.REVISION_STRATEGIE_DEMANDEE.value:
                counters[2] += 1

    cand_stats_by_source = get_channel_candidature_stats(
        session,
        offre_ids=offre_ids if department_id is not None else None,
    )

    items: list[CanalHistoriqueItem] = []
    for canal in CanalDiffusion:
        proposees, validees, revisions = strat_counts[canal]
        source = CHANNEL_TO_CANDIDATURE_SOURCE[canal]
        cand_stat = cand_stats_by_source.get(source)
        nb_cand = cand_stat.nb_candidatures if cand_stat else 0
        nb_presel = cand_stat.nb_preselectionnees if cand_stat else 0
        nb_ret = cand_stat.nb_retenues if cand_stat else 0
        items.append(
            CanalHistoriqueItem(
                canal=canal,
                nb_strategies_proposees=proposees,
                nb_strategies_validees=validees,
                nb_revisions_demandees=revisions,
                nb_candidatures=nb_cand,
                nb_preselectionnees=nb_presel,
                nb_retenues=nb_ret,
                taux_preselection=_compute_rate(nb_presel, nb_cand),
                taux_embauche=_compute_rate(nb_ret, nb_cand),
            )
        )

    return CanauxHistoriqueRead(
        department_id=department_id,
        total_offres=len(offre_ids),
        total_strategies=len(strategies),
        items=items,
    )


def list_recruteur_offre_ids(session: Session, recruteur_id: int) -> list[int]:
    """Helper inter-modules (ABAC `audit` / `rag`) : retourne les IDs des offres d'un recruteur."""
    rows = session.exec(select(Offre.id).where(Offre.recruteur_id == recruteur_id)).all()
    return [row for row in rows if row is not None]


def list_active_offre_ids(
    session: Session,
    *,
    demande_ids: Sequence[int] | None = None,
) -> list[int]:
    """Retourne les IDs des offres actives (non clôturées et dont la demande n'est pas refusée)."""
    if demande_ids is not None and len(demande_ids) == 0:
        return []

    closed_values = tuple(status_item.value for status_item in CLOSED_OFFRE_STATUSES)
    stmt = select(Offre.id, Offre.demande_id).where(col(Offre.statut).notin_(closed_values))
    if demande_ids is not None:
        stmt = stmt.where(col(Offre.demande_id).in_(demande_ids))

    rows = session.exec(stmt).all()
    if not rows:
        return []

    candidate_demande_ids = list({demande_id for _, demande_id in rows})
    non_refused_demandes = filter_non_refused_demande_ids(session, candidate_demande_ids)
    return sorted(
        offre_id
        for offre_id, demande_id in rows
        if offre_id is not None and demande_id in non_refused_demandes
    )


def get_offre_audit_context(session: Session, offre_id: int) -> tuple[int | None, str | None]:
    """Retourne `(demande_id, statut)` d'une offre pour enrichir les événements `audit_logs`."""
    row = session.exec(select(Offre.demande_id, Offre.statut).where(Offre.id == offre_id)).first()
    if row is None:
        return None, None
    return row[0], row[1]


def get_offre_current_version_id(session: Session, offre_id: int) -> int | None:
    """Retourne l'`offre_versions.id` actif d'une offre (ou `fiche_version_id` en repli)."""
    offre = session.get(Offre, offre_id)
    if offre is None:
        return None
    version_id = session.exec(
        select(OffreVersion.id).where(
            OffreVersion.offre_id == offre_id,
            OffreVersion.numero == offre.version_courante,
        )
    ).first()
    if version_id is not None:
        return int(version_id)
    return offre.fiche_version_id


def list_offre_ids_by_demande_ids(session: Session, demande_ids: Sequence[int]) -> list[int]:
    """Retourne les identifiants d'offres rattachées à une liste de demandes (scope ABAC)."""
    if not demande_ids:
        return []
    rows = session.exec(select(Offre.id).where(col(Offre.demande_id).in_(demande_ids))).all()
    return sorted(row for row in rows if row is not None)


@dataclass(frozen=True, slots=True)
class OffreNotificationInfo:
    """Projection légère d'une offre consommée par `evaluations` et `notifications`."""

    id: int
    demande_id: int
    fiche_version_id: int
    titre: str
    statut: OffreStatus
    is_closed: bool


def resolve_grille_version_id(
    session: Session,
    *,
    offre_id: int | None,
    offre_version_id: int | None,
) -> int | None:
    """Résout le `fiche_versions.id` figé associé à un entretien (`offre_version_id` -> grille)."""
    if offre_version_id is not None:
        stmt = select(OffreVersion.fiche_version_id).where(OffreVersion.id == offre_version_id)
        if offre_id is not None:
            stmt = stmt.where(OffreVersion.offre_id == offre_id)
        fv_id = session.exec(stmt).first()
        if fv_id is not None:
            return int(fv_id)

    if offre_id is not None:
        offre = session.get(Offre, offre_id)
        if offre is not None:
            return int(offre.fiche_version_id)

    return None


def get_offre_notification_info(
    session: Session,
    offre_id: int,
) -> OffreNotificationInfo | None:
    """Retourne le titre lisible, le statut et le lien fiche d'une offre (sans import ORM)."""
    offre = session.get(Offre, offre_id)
    if offre is None:
        return None

    titre = session.exec(
        select(OffreVersion.intitule).where(
            OffreVersion.offre_id == offre_id,
            OffreVersion.numero == offre.version_courante,
        )
    ).first()
    if not titre:
        titre = get_fiche_version_intitule(session, offre.fiche_version_id)
    resolved_title = str(titre).strip() if titre and str(titre).strip() else f"Offre #{offre_id}"
    offre_statut = OffreStatus(offre.statut)
    return OffreNotificationInfo(
        id=_require_id(offre.id, "offre"),
        demande_id=offre.demande_id,
        fiche_version_id=offre.fiche_version_id,
        titre=resolved_title,
        statut=offre_statut,
        is_closed=offre_statut in CLOSED_OFFRE_STATUSES,
    )


@dataclass(frozen=True, slots=True)
class OffreDecisionSnapshot:
    """Projection complète d'une offre pour le module `decisions` (Étapes 8 & 9)."""

    id: int
    titre: str
    nb_postes: int
    statut: str
    demande_id: int
    manager_id: int | None
    recruteur_id: int


def get_offre_for_decision(session: Session, offre_id: int) -> OffreDecisionSnapshot | None:
    """Retourne les métadonnées d'une offre nécessaires à la synthèse et décision finale."""
    offre = session.get(Offre, offre_id)
    if offre is None:
        return None
    info = get_offre_notification_info(session, offre_id)
    titre = info.titre if info is not None else f"Offre #{offre_id}"
    demande = get_demande_snapshot(session, offre.demande_id)
    nb_postes = 1
    manager_id: int | None = None
    if demande is not None:
        manager_id = demande.manager_id
        for fv in demande.versions:
            if fv.id == offre.fiche_version_id:
                nb_postes = max(1, fv.nb_postes)
                break
        else:
            if demande.versions:
                nb_postes = max(1, demande.versions[-1].nb_postes)
    return OffreDecisionSnapshot(
        id=_require_id(offre.id, "offre"),
        titre=titre,
        nb_postes=nb_postes,
        statut=offre.statut,
        demande_id=offre.demande_id,
        manager_id=manager_id,
        recruteur_id=offre.recruteur_id,
    )


def update_offre_status_for_decision(session: Session, offre_id: int, new_status: str) -> None:
    """Met à jour le statut d'une offre dans la transaction courante (`decisions`)."""
    validated = OffreStatus(new_status)
    offre = session.get(Offre, offre_id)
    if offre is None:
        return
    offre.statut = validated.value
    session.add(offre)
    session.flush()
