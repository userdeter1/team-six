"""Logique métier du module demandes : pondération, versioning immuable et examen DRH."""

from collections import defaultdict
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func
from sqlmodel import Session, col, select

from recrutement_api.modules.audit import AuditActor, record_audit_event
from recrutement_api.modules.auth import AuthenticatedUser, UserRole
from recrutement_api.modules.demandes.errors import (
    DemandeConflictError,
    DemandeForbiddenError,
    DemandeNotFoundError,
    DemandeValidationError,
)
from recrutement_api.modules.demandes.models import (
    CritereCategorie,
    Demande,
    DemandeCause,
    DemandeCritere,
    DemandePrecision,
    DemandeStatus,
    FicheVersion,
    ModeVerification,
    utcnow,
)
from recrutement_api.modules.demandes.schemas import (
    CritereInput,
    DemandeCreate,
    DemandeCritereRead,
    DemandeDetailRead,
    DemandeListRead,
    DemandePrecisionRead,
    DemandeSuiviItemRead,
    DemandeSuiviListRead,
    DemandeSummaryRead,
    ExamenDecision,
    ExaminerDemandeRequest,
    FicheVersionInput,
    FicheVersionRead,
    LangueExigee,
    LieuRepartition,
    NewVersionRequest,
    RepondrePrecisionsRequest,
)

HUNDRED = Decimal("100.00")
TWO_PLACES = Decimal("0.01")

# Libellés explicites garantissant la distinction PRECISION_DEMANDEE ≠ REFUSEE (cas Nassim).
STATUT_LABELS: dict[DemandeStatus, str] = {
    DemandeStatus.BROUILLON: "Brouillon",
    DemandeStatus.EN_EXAMEN_DRH: "En cours d'examen DRH",
    DemandeStatus.PRECISION_DEMANDEE: "À préciser (ce n'est pas un refus)",
    DemandeStatus.REFUSEE: "Refusée (définitive)",
    DemandeStatus.OFFRE_EN_PREPARATION: "Validée — offre en préparation",
}

DEMANDE_READ_ROLES: frozenset[UserRole] = frozenset(
    {
        UserRole.MANAGER,
        UserRole.DRH,
        UserRole.RECRUTEUR,
        UserRole.EVALUATEUR_INTERNE,
        UserRole.ADMIN,
    }
)


def compute_rank_weights(criteres: Sequence[CritereInput]) -> list[tuple[CritereInput, Decimal]]:
    """Valide les rangs `1..N` et calcule ou vérifie les poids sommant exactement à `100.00`.

    - Si aucun poids n'est fourni : poids proportionnels à `(N + 1 - r)`, arrondis au centième,
      le résidu étant ajusté sur les critères de plus forte priorité pour totaliser 100.00.
    - Si des poids sont fournis manuellement : tous doivent être renseignés et sommer à `100.00`.
    """
    if not criteres:
        raise DemandeValidationError(
            "Au moins un critère est requis.",
            code="CRITERES_REQUIRED",
            field="criteres",
        )

    ordered = sorted(criteres, key=lambda c: c.rang)
    expected_ranks = list(range(1, len(ordered) + 1))
    actual_ranks = [c.rang for c in ordered]
    if actual_ranks != expected_ranks:
        raise DemandeValidationError(
            f"Les rangs des critères doivent être uniques et continus de 1 à {len(ordered)}.",
            code="INVALID_CRITERIA_RANKS",
            field="criteres",
        )

    provided_flags = [c.poids is not None for c in ordered]
    if any(provided_flags) and not all(provided_flags):
        raise DemandeValidationError(
            "Fournissez soit tous les poids manuellement, soit aucun pour le calcul automatique.",
            code="PARTIAL_CRITERIA_WEIGHTS",
            field="criteres",
        )

    if all(provided_flags):
        total = Decimal("0.00")
        result: list[tuple[CritereInput, Decimal]] = []
        for crit in ordered:
            assert crit.poids is not None  # noqa: S101 — garanti par all(provided_flags)
            weight = crit.poids.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
            if weight <= Decimal("0.00") or weight > HUNDRED:
                raise DemandeValidationError(
                    "Chaque poids manuel doit être strictement compris entre 0 et 100.",
                    code="INVALID_CRITERION_WEIGHT",
                    field="criteres",
                )
            total += weight
            result.append((crit, weight))
        if total != HUNDRED:
            raise DemandeValidationError(
                f"La somme des poids manuels doit valoir exactement 100.00 (reçu : {total}).",
                code="RG_04_WEIGHT_SUM_INVALID",
                field="criteres",
            )
        return result

    # Formule automatique : (N + 1 - r) normalisé exactement à 100.00 (en centièmes entiers).
    count = len(ordered)
    raw_units = [count + 1 - crit.rang for crit in ordered]
    denom = sum(raw_units)
    total_cents = 10000

    floors: list[int] = []
    remainders: list[tuple[int, int, int]] = []
    for idx, unit in enumerate(raw_units):
        numerator = unit * total_cents
        floor_cents = numerator // denom
        remainder = numerator % denom
        floors.append(floor_cents)
        # Tie-break : priorité au rang le plus élevé (idx le plus petit).
        remainders.append((remainder, -idx, idx))

    missing_cents = total_cents - sum(floors)
    remainders.sort(reverse=True)
    for k in range(missing_cents):
        target_idx = remainders[k][2]
        floors[target_idx] += 1

    return [
        (crit, (Decimal(cents) / Decimal(100)).quantize(TWO_PLACES))
        for crit, cents in zip(ordered, floors, strict=True)
    ]


def _validate_fiche_input(
    payload: FicheVersionInput,
) -> list[tuple[CritereInput, Decimal]]:
    """Vérifie RG-01, RG-02, RG-03 et RG-04 avant toute persistance de version."""
    if payload.cause == DemandeCause.DEPART and (
        payload.poste_remplace is None or not payload.poste_remplace.strip()
    ):
        raise DemandeValidationError(
            "Le champ 'poste_remplace' est obligatoire lorsque la cause est 'depart' (RG-02).",
            code="RG_02_POSTE_REMPLACE_REQUIRED",
            field="poste_remplace",
        )

    total_lieux = sum(lieu.nb_postes for lieu in payload.lieux)
    if total_lieux != payload.nb_postes:
        raise DemandeValidationError(
            f"La somme des postes par lieu ({total_lieux}) doit égaler nb_postes "
            f"({payload.nb_postes}) (RG-03).",
            code="RG_03_LIEUX_SUM_MISMATCH",
            field="lieux",
        )

    has_indispensable = any(
        crit.categorie == CritereCategorie.INDISPENSABLE for crit in payload.criteres
    )
    if not has_indispensable:
        raise DemandeValidationError(
            "Au moins un critère INDISPENSABLE est obligatoire (RG-01).",
            code="RG_01_INDISPENSABLE_REQUIRED",
            field="criteres",
        )

    return compute_rank_weights(payload.criteres)


def _require_id(entity_id: int | None, label: str) -> int:
    if entity_id is None:
        raise RuntimeError(f"Identifiant manquant après persistance de '{label}'.")
    return entity_id


def _audit_actor(user: AuthenticatedUser) -> AuditActor:
    return AuditActor(user_id=user.id, role=user.role.value, email=user.email)


def _create_version_records(
    session: Session,
    *,
    demande_id: int,
    numero: int,
    payload: FicheVersionInput,
    weighted_criteres: Sequence[tuple[CritereInput, Decimal]],
    author_id: int,
    locked_at: Any | None = None,
) -> FicheVersion:
    version = FicheVersion(
        demande_id=demande_id,
        numero=numero,
        cause=payload.cause.value,
        poste_remplace=payload.poste_remplace.strip() if payload.poste_remplace else None,
        justification=payload.justification,
        intitule=payload.intitule,
        missions=payload.missions,
        responsabilites=payload.responsabilites,
        nb_postes=payload.nb_postes,
        lieux_json=[lieu.model_dump(mode="json") for lieu in payload.lieux],
        experience_min_mois=payload.experience_min_mois,
        langues_json=[lang.model_dump(mode="json") for lang in payload.langues],
        date_souhaitee=payload.date_souhaitee,
        type_contrat=payload.type_contrat,
        # Toujours insérer déverrouillé afin que le trigger sur `demande_criteria`
        # autorise l'insertion atomique des critères avant le verrouillage final.
        locked_at=None,
        author_id=author_id,
        created_at=utcnow(),
    )
    session.add(version)
    session.flush()
    version_id = _require_id(version.id, "fiche_version")

    for crit, weight in weighted_criteres:
        session.add(
            DemandeCritere(
                fiche_version_id=version_id,
                libelle=crit.libelle,
                competence_id=crit.competence_id,
                categorie=crit.categorie.value,
                rang=crit.rang,
                poids=weight,
                mode_verification=crit.mode_verification.value,
                description=crit.description,
            )
        )
    session.flush()
    if locked_at is not None:
        version.locked_at = locked_at
        session.add(version)
        session.flush()
    return version


def _to_critere_read(crit: DemandeCritere) -> DemandeCritereRead:
    return DemandeCritereRead(
        id=_require_id(crit.id, "demande_criteria"),
        fiche_version_id=crit.fiche_version_id,
        libelle=crit.libelle,
        competence_id=crit.competence_id,
        categorie=CritereCategorie(crit.categorie),
        rang=crit.rang,
        poids=Decimal(crit.poids).quantize(TWO_PLACES),
        mode_verification=ModeVerification(crit.mode_verification),
        description=crit.description,
    )


def _load_versions_read(session: Session, demande_id: int) -> list[FicheVersionRead]:
    versions = list(
        session.exec(
            select(FicheVersion)
            .where(FicheVersion.demande_id == demande_id)
            .order_by(col(FicheVersion.numero).asc())
        ).all()
    )
    version_ids = [_require_id(v.id, "fiche_version") for v in versions]
    crit_by_version: dict[int, list[DemandeCritereRead]] = defaultdict(list)
    if version_ids:
        criteres = session.exec(
            select(DemandeCritere)
            .where(col(DemandeCritere.fiche_version_id).in_(version_ids))
            .order_by(col(DemandeCritere.rang).asc())
        ).all()
        for crit in criteres:
            crit_by_version[crit.fiche_version_id].append(_to_critere_read(crit))

    result: list[FicheVersionRead] = []
    for version in versions:
        version_id = _require_id(version.id, "fiche_version")
        result.append(
            FicheVersionRead(
                id=version_id,
                demande_id=version.demande_id,
                numero=version.numero,
                cause=DemandeCause(version.cause),
                poste_remplace=version.poste_remplace,
                justification=version.justification,
                intitule=version.intitule,
                missions=version.missions,
                responsabilites=version.responsabilites,
                nb_postes=version.nb_postes,
                lieux_json=[LieuRepartition.model_validate(item) for item in version.lieux_json],
                experience_min_mois=version.experience_min_mois,
                langues_json=[LangueExigee.model_validate(item) for item in version.langues_json],
                date_souhaitee=version.date_souhaitee,
                type_contrat=version.type_contrat,
                locked_at=version.locked_at,
                author_id=version.author_id,
                created_at=version.created_at,
                criteres=crit_by_version.get(version_id, []),
            )
        )
    return result


def _load_precisions_read(session: Session, demande_id: int) -> list[DemandePrecisionRead]:
    rows = session.exec(
        select(DemandePrecision)
        .where(DemandePrecision.demande_id == demande_id)
        .order_by(col(DemandePrecision.created_at).asc(), col(DemandePrecision.id).asc())
    ).all()
    return [
        DemandePrecisionRead(
            id=_require_id(row.id, "demande_precision"),
            demande_id=row.demande_id,
            fiche_version_id=row.fiche_version_id,
            question=row.question,
            champ_vise=row.champ_vise,
            posee_par=row.posee_par,
            reponse=row.reponse,
            repondu_le=row.repondu_le,
            created_at=row.created_at,
        )
        for row in rows
    ]


def _to_detail_read(session: Session, demande: Demande) -> DemandeDetailRead:
    demande_id = _require_id(demande.id, "demande")
    statut = DemandeStatus(demande.statut)
    return DemandeDetailRead(
        id=demande_id,
        department_id=demande.department_id,
        manager_id=demande.manager_id,
        statut=statut,
        statut_libelle=STATUT_LABELS[statut],
        est_refusee=statut == DemandeStatus.REFUSEE,
        version_courante=demande.version_courante,
        created_at=demande.created_at,
        versions=_load_versions_read(session, demande_id),
        precisions=_load_precisions_read(session, demande_id),
    )


def _get_demande_for_read(
    session: Session,
    user: AuthenticatedUser,
    demande_id: int,
) -> Demande:
    if user.role not in DEMANDE_READ_ROLES:
        raise DemandeForbiddenError(
            "Votre rôle ne permet pas de consulter les demandes de recrutement.",
            code="ROLE_FORBIDDEN",
        )
    demande = session.get(Demande, demande_id)
    if demande is None:
        raise DemandeNotFoundError(f"Demande {demande_id} introuvable.")
    if user.role == UserRole.MANAGER and demande.manager_id != user.id:
        # RG-31 : objet hors périmètre -> 404.
        raise DemandeNotFoundError(f"Demande {demande_id} introuvable.")
    return demande


def _get_demande_locked_for_manager(
    session: Session,
    user: AuthenticatedUser,
    demande_id: int,
) -> Demande:
    if user.role != UserRole.MANAGER:
        raise DemandeForbiddenError(
            "Seul le manager demandeur peut effectuer cette action.",
            code="MANAGER_ROLE_REQUIRED",
        )
    demande = session.exec(
        select(Demande).where(Demande.id == demande_id).with_for_update()
    ).first()
    if demande is None or demande.manager_id != user.id:
        raise DemandeNotFoundError(f"Demande {demande_id} introuvable.")
    return demande


def _get_current_version_locked(session: Session, demande: Demande) -> FicheVersion:
    demande_id = _require_id(demande.id, "demande")
    version = session.exec(
        select(FicheVersion)
        .where(
            FicheVersion.demande_id == demande_id,
            FicheVersion.numero == demande.version_courante,
        )
        .with_for_update()
    ).first()
    if version is None:
        raise RuntimeError(
            f"Version courante {demande.version_courante} introuvable pour demande {demande_id}."
        )
    return version


def create_demande(
    session: Session,
    user: AuthenticatedUser,
    payload: DemandeCreate,
) -> DemandeDetailRead:
    if user.role != UserRole.MANAGER:
        raise DemandeForbiddenError(
            "Seul un manager peut créer une demande de recrutement.",
            code="MANAGER_ROLE_REQUIRED",
        )

    weighted_criteres = _validate_fiche_input(payload)
    initial_status = (
        DemandeStatus.EN_EXAMEN_DRH if payload.soumettre_immediatement else DemandeStatus.BROUILLON
    )

    try:
        demande = Demande(
            department_id=payload.department_id,
            manager_id=user.id,
            statut=initial_status.value,
            version_courante=1,
            created_at=utcnow(),
        )
        session.add(demande)
        session.flush()
        demande_id = _require_id(demande.id, "demande")

        version = _create_version_records(
            session,
            demande_id=demande_id,
            numero=1,
            payload=payload,
            weighted_criteres=weighted_criteres,
            author_id=user.id,
        )
        version_id = _require_id(version.id, "fiche_version")

        record_audit_event(
            session,
            action="demande.creer",
            entity_type="demande",
            entity_id=demande_id,
            actor=_audit_actor(user),
            old_status=None,
            new_status=initial_status.value,
            demande_id=demande_id,
            fiche_version_id=version_id,
            metadata={
                "numero_version": 1,
                "nb_postes": payload.nb_postes,
                "nb_criteres": len(weighted_criteres),
                "soumise_immediatement": payload.soumettre_immediatement,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return _to_detail_read(session, demande)


def list_demandes(
    session: Session,
    user: AuthenticatedUser,
    *,
    department_id: int | None = None,
    statut: DemandeStatus | None = None,
    limit: int = 50,
    offset: int = 0,
) -> DemandeListRead:
    if user.role not in DEMANDE_READ_ROLES:
        raise DemandeForbiddenError(
            "Votre rôle ne permet pas de consulter les demandes de recrutement.",
            code="ROLE_FORBIDDEN",
        )

    conditions: list[Any] = []
    if user.role == UserRole.MANAGER:
        conditions.append(col(Demande.manager_id) == user.id)
    if department_id is not None:
        conditions.append(col(Demande.department_id) == department_id)
    if statut is not None:
        conditions.append(col(Demande.statut) == statut.value)

    total = int(session.exec(select(func.count()).select_from(Demande).where(*conditions)).one())

    demandes = list(
        session.exec(
            select(Demande)
            .where(*conditions)
            .order_by(col(Demande.created_at).desc(), col(Demande.id).desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )

    demande_ids = [_require_id(d.id, "demande") for d in demandes]
    current_meta: dict[tuple[int, int], tuple[str, int]] = {}
    if demande_ids:
        versions = session.exec(
            select(FicheVersion).where(col(FicheVersion.demande_id).in_(demande_ids))
        ).all()
        for version in versions:
            current_meta[(version.demande_id, version.numero)] = (
                version.intitule,
                version.nb_postes,
            )

    items: list[DemandeSummaryRead] = []
    for demande in demandes:
        demande_id = _require_id(demande.id, "demande")
        dem_statut = DemandeStatus(demande.statut)
        intitule, nb_postes = current_meta.get((demande_id, demande.version_courante), ("", 0))
        items.append(
            DemandeSummaryRead(
                id=demande_id,
                department_id=demande.department_id,
                manager_id=demande.manager_id,
                statut=dem_statut,
                statut_libelle=STATUT_LABELS[dem_statut],
                est_refusee=dem_statut == DemandeStatus.REFUSEE,
                version_courante=demande.version_courante,
                intitule_courant=intitule,
                nb_postes_courant=nb_postes,
                created_at=demande.created_at,
            )
        )

    return DemandeListRead(items=items, total=total, limit=limit, offset=offset)


def get_demande_detail(
    session: Session,
    user: AuthenticatedUser,
    demande_id: int,
) -> DemandeDetailRead:
    demande = _get_demande_for_read(session, user, demande_id)
    return _to_detail_read(session, demande)


def list_demande_versions(
    session: Session,
    user: AuthenticatedUser,
    demande_id: int,
) -> list[FicheVersionRead]:
    demande = _get_demande_for_read(session, user, demande_id)
    return _load_versions_read(session, _require_id(demande.id, "demande"))


def soumettre_demande(
    session: Session,
    user: AuthenticatedUser,
    demande_id: int,
) -> DemandeDetailRead:
    """Transition `BROUILLON` → `EN_EXAMEN_DRH` (contrôle RG-01..RG-04)."""
    try:
        demande = _get_demande_locked_for_manager(session, user, demande_id)
        if demande.statut != DemandeStatus.BROUILLON.value:
            raise DemandeConflictError(
                f"Impossible de soumettre une demande en statut '{demande.statut}'.",
                code="INVALID_DEMANDE_TRANSITION",
            )

        version = _get_current_version_locked(session, demande)
        version_id = _require_id(version.id, "fiche_version")
        criteres = list(
            session.exec(
                select(DemandeCritere).where(DemandeCritere.fiche_version_id == version_id)
            ).all()
        )
        if not any(c.categorie == CritereCategorie.INDISPENSABLE.value for c in criteres):
            raise DemandeValidationError(
                "Au moins un critère INDISPENSABLE est requis pour soumettre (RG-01).",
                code="RG_01_INDISPENSABLE_REQUIRED",
                field="criteres",
            )
        weight_sum = sum((Decimal(c.poids) for c in criteres), Decimal("0.00"))
        if weight_sum != HUNDRED:
            raise DemandeValidationError(
                f"La somme des poids doit valoir 100.00 (actuel : {weight_sum}).",
                code="RG_04_WEIGHT_SUM_INVALID",
                field="criteres",
            )

        old_status = demande.statut
        demande.statut = DemandeStatus.EN_EXAMEN_DRH.value
        session.add(demande)
        session.flush()

        record_audit_event(
            session,
            action="demande.soumettre",
            entity_type="demande",
            entity_id=demande_id,
            actor=_audit_actor(user),
            old_status=old_status,
            new_status=demande.statut,
            demande_id=demande_id,
            fiche_version_id=version_id,
            metadata={"numero_version": version.numero},
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return _to_detail_read(session, demande)


def examiner_demande(
    session: Session,
    user: AuthenticatedUser,
    demande_id: int,
    payload: ExaminerDemandeRequest,
) -> DemandeDetailRead:
    """Examen DRH : VALIDER (fige vN avec locked_at), PRECISION_DEMANDEE (≠ refus) ou REFUSER."""
    if user.role != UserRole.DRH:
        raise DemandeForbiddenError(
            "Seule la DRH peut valider, refuser ou demander des précisions (RG-07).",
            code="RG_07_DRH_REQUIRED",
        )

    cleaned_motif = payload.motif.strip() if payload.motif else None
    if payload.decision == ExamenDecision.PRECISION_DEMANDEE and not payload.questions:
        raise DemandeValidationError(
            "Une demande de précision doit contenir au moins une question ciblée (RG-08).",
            code="RG_08_QUESTIONS_REQUIRED",
            field="questions",
        )
    if payload.decision == ExamenDecision.REFUSER and not cleaned_motif:
        raise DemandeValidationError(
            "Un motif est obligatoire pour refuser une demande (RG-09).",
            code="RG_09_MOTIF_REQUIRED",
            field="motif",
        )

    try:
        demande = session.exec(
            select(Demande).where(Demande.id == demande_id).with_for_update()
        ).first()
        if demande is None:
            raise DemandeNotFoundError(f"Demande {demande_id} introuvable.")

        if demande.statut != DemandeStatus.EN_EXAMEN_DRH.value:
            raise DemandeConflictError(
                f"Impossible d'examiner une demande en statut '{demande.statut}'.",
                code="INVALID_DEMANDE_TRANSITION",
            )

        version = _get_current_version_locked(session, demande)
        version_id = _require_id(version.id, "fiche_version")
        old_status = demande.statut
        now = utcnow()

        if payload.decision == ExamenDecision.VALIDER:
            version.locked_at = now
            session.add(version)
            demande.statut = DemandeStatus.OFFRE_EN_PREPARATION.value
            action = "demande.valider"
            metadata: dict[str, Any] = {"numero_version": version.numero, "locked": True}
        elif payload.decision == ExamenDecision.PRECISION_DEMANDEE:
            demande.statut = DemandeStatus.PRECISION_DEMANDEE.value
            for q in payload.questions:
                session.add(
                    DemandePrecision(
                        demande_id=demande_id,
                        fiche_version_id=version_id,
                        question=q.question,
                        champ_vise=q.champ_vise,
                        posee_par=user.id,
                        created_at=now,
                    )
                )
            action = "demande.demander_precision"
            metadata = {
                "numero_version": version.numero,
                "nb_questions": len(payload.questions),
                "est_refus": False,
            }
        else:
            demande.statut = DemandeStatus.REFUSEE.value
            action = "demande.refuser"
            metadata = {"numero_version": version.numero, "est_refus": True}

        session.add(demande)
        session.flush()

        record_audit_event(
            session,
            action=action,
            entity_type="demande",
            entity_id=demande_id,
            actor=_audit_actor(user),
            old_status=old_status,
            new_status=demande.statut,
            motif=cleaned_motif,
            demande_id=demande_id,
            fiche_version_id=version_id,
            metadata=metadata,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return _to_detail_read(session, demande)


def repondre_precisions(
    session: Session,
    user: AuthenticatedUser,
    demande_id: int,
    payload: RepondrePrecisionsRequest,
) -> DemandeDetailRead:
    """Répond aux questions DRH et crée une nouvelle version sans écraser la précédente."""
    weighted_criteres = _validate_fiche_input(payload.nouvelle_version)

    try:
        demande = _get_demande_locked_for_manager(session, user, demande_id)
        if demande.statut != DemandeStatus.PRECISION_DEMANDEE.value:
            raise DemandeConflictError(
                f"Impossible de répondre aux précisions en statut '{demande.statut}'.",
                code="INVALID_DEMANDE_TRANSITION",
            )

        now = utcnow()
        old_version = _get_current_version_locked(session, demande)
        if old_version.locked_at is None:
            # Fige la version questionnée afin que son historique reste strictement intact.
            old_version.locked_at = now
            session.add(old_version)
            session.flush()

        if payload.reponses:
            precision_rows = {
                _require_id(row.id, "demande_precision"): row
                for row in session.exec(
                    select(DemandePrecision).where(DemandePrecision.demande_id == demande_id)
                ).all()
            }
            for item in payload.reponses:
                target = precision_rows.get(item.precision_id)
                if target is None:
                    raise DemandeValidationError(
                        f"Question de précision {item.precision_id} introuvable sur cette demande.",
                        code="PRECISION_NOT_FOUND",
                        field="reponses",
                    )
                target.reponse = item.reponse
                target.repondu_le = now
                session.add(target)

        next_numero = demande.version_courante + 1
        new_version = _create_version_records(
            session,
            demande_id=demande_id,
            numero=next_numero,
            payload=payload.nouvelle_version,
            weighted_criteres=weighted_criteres,
            author_id=user.id,
        )
        new_version_id = _require_id(new_version.id, "fiche_version")

        old_status = demande.statut
        demande.version_courante = next_numero
        demande.statut = DemandeStatus.EN_EXAMEN_DRH.value
        session.add(demande)
        session.flush()

        record_audit_event(
            session,
            action="demande.repondre_precisions",
            entity_type="demande",
            entity_id=demande_id,
            actor=_audit_actor(user),
            old_status=old_status,
            new_status=demande.statut,
            demande_id=demande_id,
            fiche_version_id=new_version_id,
            metadata={
                "ancienne_version": old_version.numero,
                "nouvelle_version": next_numero,
                "nb_reponses": len(payload.reponses),
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return _to_detail_read(session, demande)


def create_new_version_post_validation(
    session: Session,
    user: AuthenticatedUser,
    demande_id: int,
    payload: NewVersionRequest,
) -> DemandeDetailRead:
    """Crée une version `v2`, `v3`… immuable après validation sans modifier `v1`."""
    if user.role not in {UserRole.MANAGER, UserRole.DRH}:
        raise DemandeForbiddenError(
            "Seuls le manager demandeur ou la DRH peuvent créer une nouvelle version.",
            code="FORBIDDEN",
        )

    weighted_criteres = _validate_fiche_input(payload)

    try:
        demande = session.exec(
            select(Demande).where(Demande.id == demande_id).with_for_update()
        ).first()
        if demande is None:
            raise DemandeNotFoundError(f"Demande {demande_id} introuvable.")
        if user.role == UserRole.MANAGER and demande.manager_id != user.id:
            raise DemandeNotFoundError(f"Demande {demande_id} introuvable.")
        if demande.statut != DemandeStatus.OFFRE_EN_PREPARATION.value:
            raise DemandeConflictError(
                "Une nouvelle version post-validation ne peut être créée qu'après validation DRH.",
                code="DEMANDE_NOT_VALIDATED",
            )

        now = utcnow()
        previous_version = _get_current_version_locked(session, demande)
        next_numero = demande.version_courante + 1
        new_version = _create_version_records(
            session,
            demande_id=demande_id,
            numero=next_numero,
            payload=payload,
            weighted_criteres=weighted_criteres,
            author_id=user.id,
            locked_at=now,
        )
        new_version_id = _require_id(new_version.id, "fiche_version")

        demande.version_courante = next_numero
        session.add(demande)
        session.flush()

        record_audit_event(
            session,
            action="demande.nouvelle_version",
            entity_type="fiche_version",
            entity_id=new_version_id,
            actor=_audit_actor(user),
            old_status=demande.statut,
            new_status=demande.statut,
            motif=payload.motif_modification,
            demande_id=demande_id,
            fiche_version_id=new_version_id,
            metadata={
                "ancienne_version": previous_version.numero,
                "nouvelle_version": next_numero,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise

    return _to_detail_read(session, demande)


# ---------------------------------------------------------------------------
# Helpers inter-modules en lecture seule (consommés par offres / audit / IA)
# ---------------------------------------------------------------------------


def get_demande_snapshot(session: Session, demande_id: int) -> DemandeDetailRead | None:
    """Retourne le détail complet d'une demande pour contrôle inter-modules (sans import ORM)."""
    demande = session.get(Demande, demande_id)
    if demande is None:
        return None
    return _to_detail_read(session, demande)


def get_fiche_version_criteres(
    session: Session,
    fiche_version_id: int,
    *,
    evaluable: bool | None = None,
) -> list[DemandeCritereRead]:
    """Retourne les critères ordonnés d'une `fiche_version_id`, filtrables par évaluabilité."""
    stmt = select(DemandeCritere).where(DemandeCritere.fiche_version_id == fiche_version_id)
    if evaluable is True:
        stmt = stmt.where(col(DemandeCritere.mode_verification) != ModeVerification.CV.value)
    elif evaluable is False:
        stmt = stmt.where(col(DemandeCritere.mode_verification) == ModeVerification.CV.value)

    rows = session.exec(stmt.order_by(col(DemandeCritere.rang).asc())).all()
    return [_to_critere_read(row) for row in rows]


def list_manager_demande_ids(session: Session, manager_id: int) -> list[int]:
    """Retourne les identifiants de demandes appartenant au manager (scope ABAC)."""
    rows = session.exec(select(Demande.id).where(Demande.manager_id == manager_id)).all()
    return [row for row in rows if row is not None]


def list_demande_ids_by_department(session: Session, department_id: int) -> list[int]:
    """Retourne les identifiants de demandes rattachées à un département."""
    rows = session.exec(select(Demande.id).where(Demande.department_id == department_id)).all()
    return [row for row in rows if row is not None]


def map_demande_departments(session: Session, demande_ids: Sequence[int]) -> dict[int, int]:
    """Associe chaque `demande_id` à son `department_id` en une seule requête."""
    if not demande_ids:
        return {}
    rows = session.exec(
        select(Demande.id, Demande.department_id).where(col(Demande.id).in_(demande_ids))
    ).all()
    return {demande_id: dept_id for demande_id, dept_id in rows if demande_id is not None}


def filter_non_refused_demande_ids(session: Session, demande_ids: Sequence[int]) -> set[int]:
    """Retourne les identifiants de demandes dont le statut n'est pas `REFUSEE` (ABAC)."""
    if not demande_ids:
        return set()
    rows = session.exec(
        select(Demande.id).where(
            col(Demande.id).in_(demande_ids),
            col(Demande.statut) != DemandeStatus.REFUSEE.value,
        )
    ).all()
    return {row for row in rows if row is not None}


def get_criteres_competence_map(
    session: Session,
    critere_ids: Sequence[int],
) -> dict[int, int | None]:
    """Associe chaque `demande_criteria.id` à son `competence_id` en une seule requête (RG-19)."""
    unique_ids = sorted(set(critere_ids))
    if not unique_ids:
        return {}
    rows = session.exec(
        select(DemandeCritere.id, DemandeCritere.competence_id).where(
            col(DemandeCritere.id).in_(unique_ids)
        )
    ).all()
    return {crit_id: comp_id for crit_id, comp_id in rows if crit_id is not None}


def get_fiche_version_numero_map(
    session: Session,
    fiche_version_ids: Sequence[int],
) -> dict[int, int]:
    """Associe chaque `fiche_versions.id` à son numéro de version (v1, v2…) en une requête."""
    unique_ids = sorted(set(fiche_version_ids))
    if not unique_ids:
        return {}
    rows = session.exec(
        select(FicheVersion.id, FicheVersion.numero).where(col(FicheVersion.id).in_(unique_ids))
    ).all()
    return {fv_id: int(numero) for fv_id, numero in rows if fv_id is not None}


def get_fiche_version_intitule(session: Session, fiche_version_id: int) -> str | None:
    """Retourne l'intitulé d'une `fiche_version` (utilisé en repli pour les titres d'offre)."""
    row = session.exec(
        select(FicheVersion.intitule).where(FicheVersion.id == fiche_version_id)
    ).first()
    return str(row) if row is not None else None


# ---------------------------------------------------------------------------
# Suivi consolidé des demandes sur les 9 étapes, strictement cloisonné par rôle
# ---------------------------------------------------------------------------

_ETAPE_LABELS: dict[int, str] = {
    1: "Expression du besoin",
    2: "Examen et lancement DRH",
    3: "Définition du profil",
    4: "Stratégie et diffusion",
    5: "Réception des candidatures",
    6: "Présélection",
    7: "Évaluation des candidats",
    8: "Synthèse des évaluations",
    9: "Décision finale",
}

_SUIVI_SCOPE_DESCRIPTIONS: dict[UserRole, str] = {
    UserRole.MANAGER: (
        "Suivi en temps réel de vos propres demandes de recrutement (statuts, précisions DRH, "
        "offre liée et avancée vers la décision finale)."
    ),
    UserRole.DRH: (
        "Vue consolidée de toutes les demandes de recrutement de l'entreprise sur les 9 étapes "
        "(examen, stratégies, évaluations et décisions finales)."
    ),
    UserRole.RECRUTEUR: (
        "Suivi des demandes validées par la DRH dont vous pilotez l'offre, la stratégie de "
        "diffusion, les candidatures et la synthèse."
    ),
    UserRole.EVALUATEUR_INTERNE: (
        "Suivi des demandes arrivées en phase d'évaluation : candidats présélectionnés, "
        "entretiens planifiés, confirmés ou à reprogrammer."
    ),
    UserRole.EVALUATEUR: (
        "Suivi restreint aux seuls postes correspondant aux entretiens qui vous sont "
        "activement assignés (moindre privilège ABAC)."
    ),
    UserRole.ADMIN: (
        "Supervision transverse de l'ensemble des demandes et campagnes de recrutement."
    ),
}


def _compute_etape_courante(
    demande_statut: DemandeStatus,
    offre_statut: str | None,
    candidatures_preselectionnees: int,
) -> tuple[int, str]:
    if demande_statut == DemandeStatus.BROUILLON:
        return 1, _ETAPE_LABELS[1]
    if demande_statut in (
        DemandeStatus.EN_EXAMEN_DRH,
        DemandeStatus.PRECISION_DEMANDEE,
        DemandeStatus.REFUSEE,
    ):
        return 2, _ETAPE_LABELS[2]
    if offre_statut is None or offre_statut == "BROUILLON":
        return 3, _ETAPE_LABELS[3]
    if offre_statut in ("STRATEGIE_A_VALIDER", "REVISION_STRATEGIE_DEMANDEE"):
        return 4, _ETAPE_LABELS[4]
    if offre_statut == "OUVERTE_PRESELECTION":
        step = 6 if candidatures_preselectionnees > 0 else 5
        return step, _ETAPE_LABELS[step]
    if offre_statut == "EN_EVALUATION":
        return 7, _ETAPE_LABELS[7]
    if offre_statut == "EN_SYNTHESE":
        return 8, _ETAPE_LABELS[8]
    return 9, _ETAPE_LABELS[9]


def list_demandes_suivi(
    session: Session,
    current_user: AuthenticatedUser,
) -> DemandeSuiviListRead:
    """Retourne le suivi des demandes sur 9 étapes, filtré selon les permissions du rôle."""
    from recrutement_api.modules.candidatures.service import list_offre_candidatures
    from recrutement_api.modules.entretiens import list_entretiens
    from recrutement_api.modules.offres.service import list_offres
    from recrutement_api.modules.organisation.service import get_department_name

    if current_user.role == UserRole.CANDIDAT:
        raise DemandeForbiddenError(
            "L'espace candidat dispose de son propre suivi de candidatures.",
            code="ROLE_FORBIDDEN",
        )

    scope_desc = _SUIVI_SCOPE_DESCRIPTIONS.get(
        current_user.role, "Suivi de l'avancement des recrutements."
    )

    # 1. Entretiens visibles selon le rôle (strictement filtrés ABAC pour `evaluateur`)
    entretiens_by_offre: dict[int, list[Any]] = defaultdict(list)
    try:
        ent_page = list_entretiens(session, current_user, limit=100, offset=0)
        for ent in ent_page.items:
            if ent.offre_id is not None:
                entretiens_by_offre[ent.offre_id].append(ent)
    except Exception:
        entretiens_by_offre = defaultdict(list)

    # 2. Offres visibles (pour enrichissement et liaison demande <-> offre)
    offre_by_demande: dict[int, Any] = {}
    if current_user.role == UserRole.EVALUATEUR:
        from recrutement_api.modules.offres.service import get_offre_audit_context

        allowed_demande_ids: set[int] = set()
        for oid in entretiens_by_offre:
            did, _ = get_offre_audit_context(session, oid)
            if did is not None:
                allowed_demande_ids.add(did)
                offre_by_demande[did] = {"id": oid, "statut": "EN_EVALUATION"}
        if not allowed_demande_ids:
            return DemandeSuiviListRead(
                role=current_user.role.value,
                scope_description=scope_desc,
                items=[],
                total=0,
            )
        demandes = list(
            session.exec(
                select(Demande)
                .where(col(Demande.id).in_(sorted(allowed_demande_ids)))
                .order_by(col(Demande.created_at).desc(), col(Demande.id).desc())
            ).all()
        )
    else:
        try:
            offres_page = list_offres(session, current_user, limit=100, offset=0)
            for offre in offres_page.items:
                offre_by_demande[offre.demande_id] = {
                    "id": offre.id,
                    "statut": offre.statut.value,
                }
        except Exception:
            offre_by_demande = {}

        stmt = select(Demande)
        if current_user.role == UserRole.MANAGER:
            stmt = stmt.where(Demande.manager_id == current_user.id)
        elif current_user.role in (UserRole.RECRUTEUR, UserRole.EVALUATEUR_INTERNE):
            stmt = stmt.where(Demande.statut == DemandeStatus.OFFRE_EN_PREPARATION.value)
        demandes = list(
            session.exec(
                stmt.order_by(col(Demande.created_at).desc(), col(Demande.id).desc()).limit(100)
            ).all()
        )

    if not demandes:
        return DemandeSuiviListRead(
            role=current_user.role.value,
            scope_description=scope_desc,
            items=[],
            total=0,
        )

    demande_ids = [_require_id(d.id, "demande") for d in demandes]
    versions_rows = session.exec(
        select(FicheVersion).where(col(FicheVersion.demande_id).in_(demande_ids))
    ).all()
    version_by_key: dict[tuple[int, int], FicheVersion] = {
        (v.demande_id, v.numero): v for v in versions_rows
    }

    precisions_count_by_demande: dict[int, int] = defaultdict(int)
    if current_user.role in (UserRole.MANAGER, UserRole.DRH, UserRole.ADMIN):
        prec_rows = session.exec(
            select(DemandePrecision).where(
                col(DemandePrecision.demande_id).in_(demande_ids),
                col(DemandePrecision.reponse).is_(None),
            )
        ).all()
        for p in prec_rows:
            precisions_count_by_demande[p.demande_id] += 1

    items: list[DemandeSuiviItemRead] = []
    for demande in demandes:
        did = _require_id(demande.id, "demande")
        offre_info = offre_by_demande.get(did)
        if current_user.role == UserRole.EVALUATEUR_INTERNE and offre_info is None:
            continue

        statut = DemandeStatus(demande.statut)
        cur_ver = version_by_key.get((did, demande.version_courante))
        intitule = cur_ver.intitule if cur_ver is not None else f"Demande #{did}"
        nb_postes = cur_ver.nb_postes if cur_ver is not None else 1
        dept_nom = get_department_name(session, demande.department_id)

        offre_id: int | None = int(offre_info["id"]) if offre_info is not None else None
        offre_statut: str | None = str(offre_info["statut"]) if offre_info is not None else None

        cand_total: int | None = None
        cand_presel: int | None = None
        if offre_id is not None and current_user.role in (
            UserRole.DRH,
            UserRole.RECRUTEUR,
            UserRole.EVALUATEUR_INTERNE,
            UserRole.MANAGER,
            UserRole.ADMIN,
        ):
            try:
                cands_page = list_offre_candidatures(
                    session, offre_id=offre_id, page=1, page_size=100
                )
                cand_total = cands_page.total
                cand_presel = sum(
                    1
                    for c in cands_page.items
                    if c.statut.value
                    in (
                        "PRESELECTIONNEE",
                        "ENTRETIEN_PLANIFIE",
                        "REPORT_A_TRAITER",
                        "REPROGRAMME",
                        "EVALUEE",
                        "EN_DECISION",
                        "RETENUE",
                    )
                )
            except Exception:
                cand_total = None
                cand_presel = None

        ent_list = entretiens_by_offre.get(offre_id, []) if offre_id is not None else []
        ent_total: int | None = len(ent_list) if offre_id is not None else None
        ent_confirmes: int | None = (
            sum(1 for e in ent_list if e.statut.value == "CONFIRME")
            if offre_id is not None
            else None
        )
        ent_report: int | None = (
            sum(1 for e in ent_list if e.statut.value == "REPORT_A_TRAITER")
            if offre_id is not None
            else None
        )

        etape_num, etape_label = _compute_etape_courante(statut, offre_statut, cand_presel or 0)
        prec_pending = precisions_count_by_demande.get(did, 0)

        if current_user.role == UserRole.EVALUATEUR:
            role_resume = (
                f"{ent_total or 0} entretien(s) qui vous sont assignés "
                f"({ent_confirmes or 0} confirmé(s))."
            )
        elif current_user.role == UserRole.EVALUATEUR_INTERNE:
            role_resume = (
                f"{cand_presel or 0} candidat(s) présélectionné(s) · "
                f"{ent_total or 0} entretien(s) planifié(s)"
                + (f" · {ent_report} report(s) à traiter" if ent_report and ent_report > 0 else "")
                + "."
            )
        elif current_user.role == UserRole.MANAGER:
            if prec_pending > 0:
                role_resume = (
                    f"{prec_pending} question(s) de précision DRH en attente de votre réponse."
                )
            else:
                role_resume = f"Étape {etape_num}/9 : {etape_label} ({STATUT_LABELS[statut]})."
        elif current_user.role == UserRole.RECRUTEUR:
            role_resume = (
                f"{cand_total or 0} candidature(s) reçue(s), {cand_presel or 0} présélectionnée(s)."
            )
        else:
            role_resume = (
                f"Étape {etape_num}/9 ({etape_label})"
                + (f" · {cand_total} candidature(s)" if cand_total is not None else "")
                + (f" · {ent_total} entretien(s)" if ent_total is not None else "")
                + "."
            )

        items.append(
            DemandeSuiviItemRead(
                demande_id=did,
                intitule=intitule,
                department_nom=dept_nom,
                statut_demande=statut,
                statut_libelle=STATUT_LABELS[statut],
                etape_courante=etape_num,
                etape_libelle=etape_label,
                nb_postes=nb_postes,
                version_courante=demande.version_courante,
                created_at=demande.created_at,
                offre_id=offre_id,
                offre_statut=offre_statut,
                precisions_en_attente=prec_pending,
                candidatures_total=cand_total,
                candidatures_preselectionnees=cand_presel,
                entretiens_total=ent_total,
                entretiens_confirmes=ent_confirmes,
                entretiens_a_reprogrammer=ent_report,
                role_resume=role_resume,
            )
        )

    return DemandeSuiviListRead(
        role=current_user.role.value,
        scope_description=scope_desc,
        items=items,
        total=len(items),
    )
