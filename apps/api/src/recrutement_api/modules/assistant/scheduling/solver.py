"""Solveur déterministe sous contraintes `draft_schedule` pour l'agent A7 (AI-08, #28).

Principe d'architecture (`architecture-agentique.md` Fiche A7 & § Catalogue des outils) :
`draft_schedule` est volontairement du **code déterministe** et jamais du LLM :
- Vérifie RG-19 : chaque compétence évaluable est couverte par au moins un évaluateur
  éligible (`niveau >= 4`, non présent dans `exclus`).
- Vérifie RG-20 : **zéro chevauchement** sur les créneaux principaux de chaque évaluateur
  et de chaque candidat.
- Applique l'Option B (RG-21) : génère **2 à 4 plages proposées** par entretien.
- Respecte les contraintes candidats (ex. préférences horaires / indisponibilités) et, en mode
  désistement (scénario Mehdi), privilégie un remplaçant sur le **même créneau** pour éviter
  de déplacer le candidat.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MIN_EVALUATOR_LEVEL = 4
DEFAULT_INTERVIEW_DURATION_MINUTES = 45
MIN_OPTION_B_SLOTS = 2
MAX_OPTION_B_SLOTS = 4

InterviewTypeCode = Literal["RH", "TECHNIQUE", "MANAGER", "TEST", "MISE_EN_SITUATION"]
ModaliteCode = Literal["presentiel", "visio"]


class TimeSlot(BaseModel):
    """Plage horaire normalisée (`end_at > start_at`)."""

    model_config = ConfigDict(extra="forbid")

    start_at: datetime
    end_at: datetime
    modalite: ModaliteCode = "visio"
    location_or_link: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _validate_bounds(self) -> TimeSlot:
        if self.end_at <= self.start_at:
            raise ValueError("La fin du créneau (`end_at`) doit être postérieure au début.")
        return self


class SkillCriterion(BaseModel):
    """Critère évaluable en entretien (retour de `get_skills_to_assess`)."""

    model_config = ConfigDict(extra="forbid")

    critere_id: int = Field(gt=0)
    libelle: str = Field(min_length=1, max_length=200)
    competence_id: int = Field(gt=0)
    niveau_requis: int = Field(default=MIN_EVALUATOR_LEVEL, ge=1, le=5)
    interview_type: InterviewTypeCode = "TECHNIQUE"


class EvaluatorSpec(BaseModel):
    """Évaluateur candidat avec ses niveaux de compétence et ses plages disponibles."""

    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(gt=0)
    nom: str = Field(min_length=1, max_length=160)
    email: str = Field(default="evaluateur@doxa.dz", max_length=200)
    competences: dict[int, int] = Field(default_factory=dict)  # competence_id -> level 1..5
    availability: list[TimeSlot] = Field(default_factory=list)


class CandidateSpec(BaseModel):
    """Candidat présélectionné avec ses préférences et contraintes horaires."""

    model_config = ConfigDict(extra="forbid")

    candidature_id: int = Field(gt=0)
    candidate_label: str = Field(min_length=1, max_length=160)
    candidate_email: str = Field(default="candidat@example.dz", max_length=200)
    preferred_slots: list[TimeSlot] = Field(default_factory=list)
    forbidden_slots: list[TimeSlot] = Field(default_factory=list)
    existing_slot: TimeSlot | None = None


class UncoveredSkill(BaseModel):
    """Compétence sans aucun évaluateur éligible disponible -> déclenche une escalade."""

    model_config = ConfigDict(extra="forbid")

    critere_id: int = Field(gt=0)
    competence_id: int = Field(gt=0)
    libelle: str
    reason: str


class ScheduleConflict(BaseModel):
    """Conflit détecté par `draft_schedule` et renvoyé à A7 pour chercher une alternative."""

    model_config = ConfigDict(extra="forbid")

    code: Literal[
        "UNCOVERED_SKILL",
        "EVALUATOR_UNAVAILABLE",
        "INSUFFICIENT_SLOTS",
        "CANDIDATE_CONFLICT",
    ]
    message: str
    candidature_id: int | None = None
    evaluator_id: int | None = None
    competence_id: int | None = None


class ScheduledInterview(BaseModel):
    """Entretien planifié sans conflit avec 2 à 4 plages proposées (Option B)."""

    model_config = ConfigDict(extra="forbid")

    candidature_id: int = Field(gt=0)
    candidate_label: str = Field(min_length=1, max_length=160)
    candidate_email: str = Field(default="candidat@example.dz", max_length=200)
    interview_type: InterviewTypeCode = "TECHNIQUE"
    evaluator_ids: list[int] = Field(min_length=1)
    evaluator_names: list[str] = Field(min_length=1)
    assigned_critere_ids: list[int] = Field(min_length=1)
    assigned_criteria: list[str] = Field(min_length=1)
    proposed_slots: list[TimeSlot] = Field(
        min_length=MIN_OPTION_B_SLOTS,
        max_length=MAX_OPTION_B_SLOTS,
    )
    preserved_existing_slot: bool = False


class DraftScheduleResult(BaseModel):
    """Sortie complète et vérifiable du solveur `draft_schedule`."""

    model_config = ConfigDict(extra="forbid")

    is_complete: bool
    entries: list[ScheduledInterview] = Field(default_factory=list)
    conflicts: list[ScheduleConflict] = Field(default_factory=list)
    uncovered_skills: list[UncoveredSkill] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Utilitaires d'intervalles & vérifications mathématiques (RG-20)
# ---------------------------------------------------------------------------


def slots_overlap(a: TimeSlot, b: TimeSlot) -> bool:
    """Retourne True ssi deux intervalles `[start_at, end_at)` se chevauchent strictement."""
    return a.start_at < b.end_at and b.start_at < a.end_at


def _slot_contains(outer: TimeSlot, inner: TimeSlot) -> bool:
    return outer.start_at <= inner.start_at and outer.end_at >= inner.end_at


def _split_into_atomic_slots(
    window: TimeSlot,
    *,
    duration_minutes: int,
) -> list[TimeSlot]:
    """Découpe une plage libre continue en créneaux élémentaires de `duration_minutes`."""
    step = timedelta(minutes=duration_minutes)
    out: list[TimeSlot] = []
    cursor = window.start_at
    while cursor + step <= window.end_at:
        out.append(
            TimeSlot(
                start_at=cursor,
                end_at=cursor + step,
                modalite=window.modalite,
                location_or_link=window.location_or_link,
            )
        )
        cursor += step
    return out


def _intersect_two_slot_lists(
    list_a: list[TimeSlot],
    list_b: list[TimeSlot],
) -> list[TimeSlot]:
    """Calcule l'intersection exacte de deux ensembles de plages horaires."""
    intersections: list[TimeSlot] = []
    for a in list_a:
        for b in list_b:
            start = max(a.start_at, b.start_at)
            end = min(a.end_at, b.end_at)
            if end > start:
                intersections.append(
                    TimeSlot(
                        start_at=start,
                        end_at=end,
                        modalite=a.modalite,
                        location_or_link=a.location_or_link or b.location_or_link,
                    )
                )
    return intersections


def _select_covering_team(
    criteres: list[SkillCriterion],
    eligible_by_critere: dict[int, list[EvaluatorSpec]],
    *,
    evaluator_load: dict[int, int],
) -> list[EvaluatorSpec]:
    """Sélectionne un ensemble minimal d'évaluateurs éligibles couvrant tous les critères."""
    uncovered = {c.critere_id for c in criteres}
    chosen: list[EvaluatorSpec] = []
    chosen_ids: set[int] = set()

    while uncovered:
        # Score glouton : couvre le plus de critères restants, avec le plus de dispos & moins chargé
        candidates_map: dict[int, EvaluatorSpec] = {}
        coverage_count: dict[int, int] = {}
        for cid in uncovered:
            for ev in eligible_by_critere.get(cid, []):
                if ev.user_id in chosen_ids:
                    continue
                candidates_map[ev.user_id] = ev
                coverage_count[ev.user_id] = coverage_count.get(ev.user_id, 0) + 1

        if not candidates_map:
            break

        best_id = max(
            candidates_map,
            key=lambda uid: (
                coverage_count[uid],
                len(candidates_map[uid].availability),
                -evaluator_load.get(uid, 0),
                -uid,
            ),
        )
        best_ev = candidates_map[best_id]
        chosen.append(best_ev)
        chosen_ids.add(best_id)
        for cid in list(uncovered):
            if any(ev.user_id == best_id for ev in eligible_by_critere.get(cid, [])):
                uncovered.discard(cid)

    return chosen


def verify_zero_overlaps(entries: list[ScheduledInterview]) -> list[str]:
    """Contrôle post-calcul garantissant zéro chevauchement évaluateur et candidat (RG-20)."""
    errors: list[str] = []
    eval_slots: dict[int, list[tuple[int, TimeSlot]]] = {}
    cand_slots: dict[int, list[TimeSlot]] = {}

    for entry in entries:
        primary = entry.proposed_slots[0]
        # Vérifie l'absence de doublon/chevauchement entre les plages proposées du même entretien
        for idx_i, slot_i in enumerate(entry.proposed_slots):
            for slot_j in entry.proposed_slots[idx_i + 1 :]:
                if slots_overlap(slot_i, slot_j):
                    errors.append(
                        f"Chevauchement interne sur les plages proposées de "
                        f"candidature #{entry.candidature_id}."
                    )

        # Vérifie zéro chevauchement pour le candidat
        for prev in cand_slots.get(entry.candidature_id, []):
            if slots_overlap(prev, primary):
                errors.append(f"Chevauchement candidat sur candidature #{entry.candidature_id}.")
        cand_slots.setdefault(entry.candidature_id, []).append(primary)

        # Vérifie zéro chevauchement pour chaque évaluateur affecté
        for ev_id in entry.evaluator_ids:
            for other_cid, prev in eval_slots.get(ev_id, []):
                if slots_overlap(prev, primary):
                    errors.append(
                        f"Chevauchement évaluateur #{ev_id} entre candidatures "
                        f"#{other_cid} et #{entry.candidature_id}."
                    )
            eval_slots.setdefault(ev_id, []).append((entry.candidature_id, primary))

    return errors


# ---------------------------------------------------------------------------
# Solveur principal `draft_schedule`
# ---------------------------------------------------------------------------


def draft_schedule(
    *,
    criteres: list[SkillCriterion],
    candidats: list[CandidateSpec],
    evaluators: list[EvaluatorSpec],
    exclus: list[int] | set[int] | None = None,
    duration_minutes: int = DEFAULT_INTERVIEW_DURATION_MINUTES,
    min_slots: int = MIN_OPTION_B_SLOTS,
    max_slots: int = MAX_OPTION_B_SLOTS,
) -> DraftScheduleResult:
    """Calcule un planning sans chevauchement (2 à 4 plages Option B par entretien).

    Retourne un planning complet si toutes les contraintes sont satisfaites, ou la liste
    précise des conflits / compétences non couvertes pour permettre à l'agent A7 de
    chercher une alternative ou d'escalader.
    """
    excluded_ids = {int(uid) for uid in (exclus or [])}
    active_evaluators = [ev for ev in evaluators if ev.user_id not in excluded_ids]

    uncovered_skills: list[UncoveredSkill] = []
    conflicts: list[ScheduleConflict] = []
    eligible_by_critere: dict[int, list[EvaluatorSpec]] = {}

    for crit in criteres:
        min_level = max(MIN_EVALUATOR_LEVEL, crit.niveau_requis)
        eligible = [
            ev for ev in active_evaluators if ev.competences.get(crit.competence_id, 0) >= min_level
        ]
        if not eligible:
            reason = (
                f"Aucun évaluateur disponible avec niveau >= {min_level} pour la compétence "
                f"'{crit.libelle}' (competence_id={crit.competence_id})."
            )
            uncovered_skills.append(
                UncoveredSkill(
                    critere_id=crit.critere_id,
                    competence_id=crit.competence_id,
                    libelle=crit.libelle,
                    reason=reason,
                )
            )
            conflicts.append(
                ScheduleConflict(
                    code="UNCOVERED_SKILL",
                    message=reason,
                    competence_id=crit.competence_id,
                )
            )
        else:
            eligible_by_critere[crit.critere_id] = eligible

    if uncovered_skills:
        return DraftScheduleResult(
            is_complete=False,
            entries=[],
            conflicts=conflicts,
            uncovered_skills=uncovered_skills,
        )

    booked_by_evaluator: dict[int, list[TimeSlot]] = {}
    booked_by_candidate: dict[int, list[TimeSlot]] = {}
    evaluator_load: dict[int, int] = {}
    entries: list[ScheduledInterview] = []

    primary_interview_type: InterviewTypeCode = (
        criteres[0].interview_type if criteres else "TECHNIQUE"
    )

    for cand in candidats:
        team = _select_covering_team(
            criteres,
            eligible_by_critere,
            evaluator_load=evaluator_load,
        )
        if not team:
            conflicts.append(
                ScheduleConflict(
                    code="EVALUATOR_UNAVAILABLE",
                    message=(
                        f"Impossible de constituer un jury compétent pour {cand.candidate_label}."
                    ),
                    candidature_id=cand.candidature_id,
                )
            )
            continue

        # Intersection des plages disponibles de toute l'équipe assignée
        common_windows = list(team[0].availability)
        for member in team[1:]:
            common_windows = _intersect_two_slot_lists(common_windows, list(member.availability))

        # Découpage en créneaux élémentaires (en injectant d'abord `existing_slot` s'il est libre)
        atomic_slots: list[TimeSlot] = []
        if cand.existing_slot is not None and any(
            _slot_contains(win, cand.existing_slot) for win in common_windows
        ):
            atomic_slots.append(cand.existing_slot)
        for win in common_windows:
            atomic_slots.extend(_split_into_atomic_slots(win, duration_minutes=duration_minutes))

        # Filtre les créneaux déjà réservés (évaluateur ou candidat) ou interdits par le candidat
        valid_slots: list[TimeSlot] = []
        for slot in atomic_slots:
            if any(slots_overlap(slot, forb) for forb in cand.forbidden_slots):
                continue
            if any(
                slots_overlap(slot, booked)
                for booked in booked_by_candidate.get(cand.candidature_id, [])
            ):
                continue
            if any(
                slots_overlap(slot, booked)
                for member in team
                for booked in booked_by_evaluator.get(member.user_id, [])
            ):
                continue
            if any(slots_overlap(slot, already) for already in valid_slots):
                continue
            valid_slots.append(slot)

        # Priorisation :
        # 1) Créneau existant conservé (désistement Mehdi : le candidat ne bouge pas !)
        # 2) Préférences horaires du candidat
        # 3) Ordre chronologique
        def _slot_rank(
            s: TimeSlot, *, candidate: CandidateSpec = cand
        ) -> tuple[int, int, datetime]:
            matches_existing = (
                0
                if (
                    candidate.existing_slot is not None
                    and _slot_contains(candidate.existing_slot, s)
                )
                else 1
            )
            matches_pref = (
                0 if any(_slot_contains(pref, s) for pref in candidate.preferred_slots) else 1
            )
            return (matches_existing, matches_pref, s.start_at)

        valid_slots.sort(key=_slot_rank)

        if len(valid_slots) < min_slots:
            first_busy = next(
                (member for member in team if not member.availability),
                team[0],
            )
            conflicts.append(
                ScheduleConflict(
                    code="EVALUATOR_UNAVAILABLE" if not valid_slots else "INSUFFICIENT_SLOTS",
                    message=(
                        f"Seulement {len(valid_slots)} créneau(x) libre(s) trouvé(s) pour "
                        f"{cand.candidate_label} avec {[m.nom for m in team]} "
                        f"(minimum requis : {min_slots} plages Option B)."
                    ),
                    candidature_id=cand.candidature_id,
                    evaluator_id=first_busy.user_id,
                )
            )
            continue

        chosen_slots = valid_slots[:max_slots]
        primary_slot = chosen_slots[0]
        preserved = cand.existing_slot is not None and _slot_contains(
            cand.existing_slot, primary_slot
        )

        # Réserve la plage principale pour garantir zéro chevauchement (RG-20)
        booked_by_candidate.setdefault(cand.candidature_id, []).append(primary_slot)
        for member in team:
            booked_by_evaluator.setdefault(member.user_id, []).append(primary_slot)
            evaluator_load[member.user_id] = evaluator_load.get(member.user_id, 0) + 1

        entries.append(
            ScheduledInterview(
                candidature_id=cand.candidature_id,
                candidate_label=cand.candidate_label,
                candidate_email=cand.candidate_email,
                interview_type=primary_interview_type,
                evaluator_ids=[m.user_id for m in team],
                evaluator_names=[m.nom for m in team],
                assigned_critere_ids=[c.critere_id for c in criteres],
                assigned_criteria=[c.libelle for c in criteres],
                proposed_slots=chosen_slots,
                preserved_existing_slot=preserved,
            )
        )

    overlap_errors = verify_zero_overlaps(entries)
    for err in overlap_errors:
        conflicts.append(ScheduleConflict(code="CANDIDATE_CONFLICT", message=err))

    is_complete = not conflicts and not uncovered_skills and len(entries) == len(candidats)
    return DraftScheduleResult(
        is_complete=is_complete,
        entries=entries,
        conflicts=conflicts,
        uncovered_skills=uncovered_skills,
    )


__all__ = [
    "DEFAULT_INTERVIEW_DURATION_MINUTES",
    "MAX_OPTION_B_SLOTS",
    "MIN_EVALUATOR_LEVEL",
    "MIN_OPTION_B_SLOTS",
    "CandidateSpec",
    "DraftScheduleResult",
    "EvaluatorSpec",
    "InterviewTypeCode",
    "ModaliteCode",
    "ScheduleConflict",
    "ScheduledInterview",
    "SkillCriterion",
    "TimeSlot",
    "UncoveredSkill",
    "draft_schedule",
    "slots_overlap",
    "verify_zero_overlaps",
]
