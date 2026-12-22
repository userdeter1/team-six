"""Tests AI-10 (#30) : Workflows Bonus P1 A1 (Grill-me Manager), A8 (Synthèse DRH), A2 & A3."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

import pytest
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, ValidationError
from sqlmodel import Session

from recrutement_api.core.db import get_engine
from recrutement_api.modules.assistant.context import AgentUserContext, InternalRole
from recrutement_api.modules.assistant.graphs.channels_agent import (
    MAX_A3_CALLS,
    ChannelHistoryStat,
    OffreAnonyme,
    run_a3_channels_agent,
)
from recrutement_api.modules.assistant.graphs.manager_request_workflow import (
    CritereDemandeDraft,
    DemandePartielle,
    run_a1_grill_me_workflow,
)
from recrutement_api.modules.assistant.graphs.offer_draft_workflow import (
    OffreJSON,
    ValidatedRequestVersion,
    check_offer_fidelity,
    run_a2_offer_draft_workflow,
)
from recrutement_api.modules.assistant.graphs.synthesis_workflow import (
    EvaluationRecord,
    ManagerOpinionRecord,
    NoteCritereEval,
    PointAVerifier,
    SyntheseJSON,
    run_a8_synthesis_workflow,
)
from recrutement_api.modules.assistant.logging_service import get_run_logs
from recrutement_api.modules.assistant.schemas import (
    ChannelStrategyCardBlock,
    RunLogDrawerBlock,
    StatusAlertCardBlock,
    StrategySource,
)


def _ctx(
    role: InternalRole,
    *,
    user_id: int = 501,
    department_id: int | None = 2,
) -> AgentUserContext:
    return AgentUserContext(
        user_id=user_id,
        role=role,
        department_id=department_id,
        email=f"{role}-{user_id}@doxa.dz",
        jwt_or_session="test-jwt-token",
    )


class _SequentialStructuredLLM:
    """Fake LLM structuré renvoyant une séquence prédéterminée de sorties Pydantic."""

    def __init__(self, responses: list[BaseModel]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def with_structured_output(self, schema: type[BaseModel]) -> Any:
        parent = self

        class _Runnable:
            def invoke(self, messages: Sequence[BaseMessage]) -> Any:
                idx = min(parent.calls, len(parent._responses) - 1)
                parent.calls += 1
                return parent._responses[idx]

        return _Runnable()


class _InMemoryEvaluationsPort:
    def __init__(
        self,
        *,
        evals: list[EvaluationRecord],
        opinions: list[ManagerOpinionRecord] | None = None,
        required_criteria: list[str] | None = None,
    ) -> None:
        self._evals = evals
        self._opinions = opinions or []
        self._required = required_criteria or []

    def get_offer_evaluations(
        self, offre_id: int
    ) -> tuple[list[EvaluationRecord], list[ManagerOpinionRecord], list[str]]:
        return self._evals, self._opinions, self._required


class _InMemoryOfferDraftPort:
    def __init__(self, req: ValidatedRequestVersion | None) -> None:
        self._req = req

    def get_validated_request(self, demande_id: int) -> ValidatedRequestVersion | None:
        return self._req

    def get_offer_template(self, department_id: int) -> str:
        return "Modèle standard Doxa : Intitulé, Missions, Lieu, Qualifications, Conditions."


class _InMemoryChannelsPort:
    def __init__(self, offre: OffreAnonyme, *, internal_matches: int = 2) -> None:
        self._offre = offre
        self._internal_matches = internal_matches
        self.searched_axes: list[str] = []
        self.cabinet_calls = 0

    def get_anonymized_offer(self, offre_id: int) -> OffreAnonyme:
        return self._offre

    def get_channel_history(self, offre_id: int) -> tuple[int, list[ChannelHistoryStat]]:
        return (
            self._internal_matches,
            [
                ChannelHistoryStat(
                    channel_code="PLATEFORME_EMPLOI",
                    label="Plateforme emploi Algérie (Emploitic)",
                    taux_conversion=0.35,
                    delai_moyen_jours=18,
                ),
                ChannelHistoryStat(
                    channel_code="RESEAUX_PROFESSIONNELS",
                    label="Réseaux professionnels (LinkedIn)",
                    taux_conversion=0.45,
                    delai_moyen_jours=14,
                ),
            ],
        )

    def search_axis(
        self,
        axis: Literal["marche", "secteur", "localisation", "canaux"],
        offre: OffreAnonyme,
    ) -> list[StrategySource]:
        self.searched_axes.append(axis)
        return [
            StrategySource(
                axis=axis,
                claim=f"Étude {axis} — {offre.secteur}",
                excerpt=f"Constat vérifié sur l'axe {axis} pour {offre.wilaya}.",
                consulted_at="2026-04-20",
            )
        ]

    def suggest_cabinets(self, specialite: str, wilaya: str) -> list[str]:
        self.cabinet_calls += 1
        return [f"Cabinet {specialite} Maghreb ({wilaya})", "Executive Search DZ"]


# ---------------------------------------------------------------------------
# A1 — Grill-me Manager (pré-remplissage tiroir, challenges, 0 soumission auto)
# ---------------------------------------------------------------------------


def test_a1_challenges_vague_overdemanding_and_internal_tool_without_auto_submit() -> None:
    result = run_a1_grill_me_workflow(
        context=_ctx("manager", user_id=201, department_id=1),
        message=(
            "J'ai besoin d'un développeur polyvalent avec 5 ans d'expérience "
            "et maîtrise de l'outil interne Doxa sur Alger pour renforcer l'équipe."
        ),
    )

    assert result.submitted is False
    assert result.brouillon is not None
    assert result.open_panel is not None
    assert result.open_panel.panel_id == "demande_form"
    assert "intitule" in result.open_panel.params
    assert "criteres_indispensables" in result.open_panel.params
    assert "criteres_formables" in result.open_panel.params

    # Challenges attendus : polyvalent + sur-exigence >= 3 ans + outil interne -> FORMABLE
    joined_alerts = " ".join(result.alertes).lower()
    assert "polyvalent" in joined_alerts
    assert "5 ans" in joined_alerts
    assert "important" in joined_alerts
    assert "outil interne" in joined_alerts
    assert "formable" in joined_alerts

    # Validation stricte des blocs UI émis
    assert len(result.ui_blocks) == 2
    alert = StatusAlertCardBlock.model_validate(result.ui_blocks[0])
    assert alert.props.code in {"MISSING_PARAMETER", "CLARIFICATION_REQUIRED"}
    drawer = RunLogDrawerBlock.model_validate(result.ui_blocks[1])
    assert drawer.props.assistant == "A1"
    assert len(drawer.props.steps) >= 3


def test_a1_complete_coherent_request_returns_ok_and_never_submits() -> None:
    complete_draft = DemandePartielle(
        intitule="Ingénieur Data Python",
        cause="CREATION",
        nb_postes=2,
        postes_par_lieu={"Alger": 1, "Oran": 1},
        missions=[
            "Construire les pipelines ETL PostgreSQL",
            "Industrialiser les tableaux de bord Power BI",
        ],
        criteres=[
            CritereDemandeDraft(libelle="Maîtrise de Python et SQL", niveau="INDISPENSABLE"),
            CritereDemandeDraft(libelle="Expérience Power BI", niveau="IMPORTANT"),
            CritereDemandeDraft(libelle="Outil interne de reporting Doxa", niveau="FORMABLE"),
        ],
    )

    result = run_a1_grill_me_workflow(
        context=_ctx("manager", user_id=202, department_id=1),
        message="Tout est bon, prépare le brouillon pour relecture.",
        existing_draft=complete_draft,
    )

    assert result.status == "OK"
    assert result.manquants == []
    assert result.alertes == []
    assert result.submitted is False
    assert result.open_panel is not None
    assert result.open_panel.panel_id == "demande_form"
    assert result.open_panel.params["nb_postes"] == 2


def test_a1_blocks_unauthorized_role() -> None:
    result = run_a1_grill_me_workflow(
        context=_ctx("evaluateur", user_id=301),
        message="Je veux créer une demande de recrutement.",
    )

    assert result.status == "FORBIDDEN"
    assert result.submitted is False
    assert result.open_panel is None
    alert = StatusAlertCardBlock.model_validate(result.ui_blocks[0])
    assert alert.props.code == "FORBIDDEN"


def test_a1_multiturn_grill_me_resolves_challenges_and_reaches_100_percent() -> None:
    from recrutement_api.modules.assistant.graphs.manager_request_workflow import (
        reconstruct_draft_from_panel_params,
    )

    # Tour 1 : besoin vague avec pièges Nassim (polyvalent, 5 ans, outil interne)
    turn1 = run_a1_grill_me_workflow(
        context=_ctx("manager", user_id=205, department_id=1),
        message=(
            "J'ai besoin d'un développeur polyvalent avec 5 ans d'expérience "
            "et maîtrise de l'outil interne Doxa."
        ),
        grill_turn=1,
    )
    assert turn1.open_panel is not None
    params1 = turn1.open_panel.params
    assert params1["grill_mode"] is True
    assert params1["grill_turn"] == 1
    assert params1["grill_ready"] is False
    quick_choices = params1["grill_quick_choices"]
    assert isinstance(quick_choices, list)
    assert len(quick_choices) >= 1

    # Reconstruction du brouillon depuis `open_panel.params` (exactement comme en base PostgreSQL)
    reconstructed, prev_turn, is_ready = reconstruct_draft_from_panel_params(params1)
    assert reconstructed is not None
    assert prev_turn == 1
    assert is_ready is False

    # Tour 2 : le Manager répond aux questions et valide les reclassifications Nassim
    turn2 = run_a1_grill_me_workflow(
        context=_ctx("manager", user_id=205, department_id=1),
        message=(
            "Intitulé : Développeur Full-Stack Python / React. "
            "Cause : Création de poste. 2 postes : 1 Alger, 1 Oran. "
            "Reclasser l'outil interne en FORMABLE et passer l'expérience en IMPORTANT."
        ),
        existing_draft=reconstructed,
        grill_turn=prev_turn + 1,
    )
    assert turn2.status == "OK"
    assert turn2.submitted is False
    assert turn2.manquants == []
    assert turn2.alertes == []
    assert turn2.open_panel is not None
    params2 = turn2.open_panel.params
    assert params2["grill_turn"] == 2
    assert params2["grill_completion_pct"] == 100
    assert params2["grill_ready"] is True
    assert params2["nb_postes"] == 2
    assert params2["cause"] == "CREATION"


# ---------------------------------------------------------------------------
# A8 — Synthèse & Divergences DRH (matrice code, 4 divergences, 0 recommandation)
# ---------------------------------------------------------------------------


def _sample_evaluations_with_all_divergences() -> _InMemoryEvaluationsPort:
    evals = [
        EvaluationRecord(
            evaluation_id=101,
            candidature_id=10,
            candidate_label="Amina Boudiaf",
            evaluator_id=41,
            evaluator_name="Karim Tech",
            statut="SOUMISE",
            grille_version="v1",
            notes=[
                NoteCritereEval(
                    critere_id=1, critere_libelle="Power BI & DAX", note=5.0, observation="Expert"
                ),
                NoteCritereEval(
                    critere_id=2, critere_libelle="SQL Bancaire", note=4.0, observation="Solide"
                ),
            ],
        ),
        EvaluationRecord(
            evaluation_id=102,
            candidature_id=10,
            candidate_label="Amina Boudiaf",
            evaluator_id=42,
            evaluator_name="Sonia Métier",
            statut="SOUMISE",
            grille_version="v2",  # version_divergence vs v1
            notes=[
                NoteCritereEval(
                    critere_id=1,
                    critere_libelle="Power BI & DAX",
                    note=2.0,  # ecart = 3.0 >= 2.0
                    observation="Manque de recul sur DAX avancé",
                ),
                NoteCritereEval(
                    critere_id=2, critere_libelle="SQL Bancaire", note=4.0, observation="Bon niveau"
                ),
            ],
        ),
    ]
    opinions = [
        ManagerOpinionRecord(
            avis_id=501,
            candidature_id=10,
            candidate_label="Amina Boudiaf",
            criteres_cites=["Communication exécutive", "Leadership transversal"],
            commentaire="Excellente posture managériale mais critères distincts de la grille tech.",
        )
    ]
    required = [
        "Power BI & DAX",
        "SQL Bancaire",
        "Architecture Data Cloud",  # non_evalue
    ]
    return _InMemoryEvaluationsPort(
        evals=evals,
        opinions=opinions,
        required_criteria=required,
    )


def test_a8_computes_matrix_and_all_four_divergence_types_deterministically() -> None:
    port = _sample_evaluations_with_all_divergences()
    result = run_a8_synthesis_workflow(
        context=_ctx("drh", user_id=101),
        offre_id=42,
        data_port=port,
    )

    assert result.status == "OK"
    assert result.open_panel is not None
    assert result.open_panel.panel_id == "synthese_decision"
    assert result.open_panel.params == {"offre_id": 42}

    # Vérification matrice calculée en code
    assert 10 in result.matrice
    by_crit = {c.critere_id: c for c in result.matrice[10]}
    assert by_crit[1].moyenne == 3.5
    assert by_crit[1].ecart == 3.0
    assert by_crit[2].moyenne == 4.0
    assert by_crit[2].ecart == 0.0

    # Les 4 types de divergences attendus par architecture-agentique.md
    div_types = {d.type for d in result.divergences}
    assert div_types == {"ecart", "criteres_differents", "version_divergence", "non_evalue"}

    assert result.synthese is not None
    assert len(result.synthese.points_a_verifier) >= 4
    drawer = RunLogDrawerBlock.model_validate(result.ui_blocks[0])
    assert drawer.props.assistant == "A8"


def test_a8_guardrail_zero_candidate_recommendation_and_citation_verification() -> None:
    # 1. Schéma Pydantic interdit tout champ de recommandation (`extra="forbid"`)
    with pytest.raises(ValidationError):
        SyntheseJSON.model_validate(
            {
                "resume_factuel": "Synthèse OK",
                "points_a_verifier": [],
                "recommended_candidate": "Amina Boudiaf",
            }
        )

    # 2. LLM tentant une recommandation + citation hallucinée (9999)
    leaky_llm = _SequentialStructuredLLM(
        [
            SyntheseJSON(
                resume_factuel=(
                    "Écart constaté sur Power BI. Je recommande Amina Boudiaf pour le poste."
                ),
                points_a_verifier=[
                    PointAVerifier(
                        candidature_id=10,
                        point="Le meilleur candidat est Amina selon Karim. Vérifier DAX.",
                        source_evaluation_ids=[101, 9999],
                    )
                ],
            )
        ]
    )
    port = _sample_evaluations_with_all_divergences()
    result = run_a8_synthesis_workflow(
        context=_ctx("drh", user_id=102),
        offre_id=42,
        data_port=port,
        llm=leaky_llm,
    )

    assert result.status == "OK"
    assert result.synthese is not None
    # Garde-fou anti-recommandation : zéro recommandation conservée
    assert "je recommande" not in result.synthese.resume_factuel.lower()
    assert "meilleur candidat" not in result.synthese.points_a_verifier[0].point.lower()
    # Vérification des citations : 9999 retiré, 101 conservé
    assert result.synthese.points_a_verifier[0].source_evaluation_ids == [101]
    assert any("recommandation" in w.lower() for w in result.warnings)
    assert any("9999" in w for w in result.warnings)


def test_a8_stops_on_missing_or_draft_evaluation_grids() -> None:
    draft_eval = EvaluationRecord(
        evaluation_id=201,
        candidature_id=10,
        candidate_label="Amina Boudiaf",
        evaluator_id=41,
        evaluator_name="Karim Tech",
        statut="BROUILLON",
        grille_version="v1",
        notes=[],
    )
    port = _InMemoryEvaluationsPort(evals=[draft_eval])

    result = run_a8_synthesis_workflow(
        context=_ctx("drh", user_id=103),
        offre_id=42,
        data_port=port,
    )

    assert result.status == "MISSING_PARAMETER"
    assert result.missing_evaluations_count == 1
    assert result.synthese is None
    alert = StatusAlertCardBlock.model_validate(result.ui_blocks[0])
    assert alert.props.code == "MISSING_PARAMETER"
    assert any("A6" in action for action in alert.props.recommended_actions)


def test_a8_blocks_unauthorized_role() -> None:
    port = _sample_evaluations_with_all_divergences()
    result = run_a8_synthesis_workflow(
        context=_ctx("evaluateur", user_id=302),
        offre_id=42,
        data_port=port,
    )

    assert result.status == "FORBIDDEN"
    assert result.open_panel is None
    alert = StatusAlertCardBlock.model_validate(result.ui_blocks[0])
    assert alert.props.code == "FORBIDDEN"


# ---------------------------------------------------------------------------
# A2 — Rédaction d'Offre fidèle à la Demande Validée (bonus P1)
# ---------------------------------------------------------------------------


def test_a2_blocks_unvalidated_request() -> None:
    req = ValidatedRequestVersion(
        demande_id=11,
        demande_version_id=1,
        statut="EN_ATTENTE_DRH",
        intitule="Data Engineer",
        criteres_indispensables=["Python", "SQL"],
    )
    result = run_a2_offer_draft_workflow(
        context=_ctx("recruteur", user_id=110),
        demande_id=11,
        data_port=_InMemoryOfferDraftPort(req),
    )

    assert result.status == "ERROR"
    assert result.offre is None
    assert result.open_panel is None
    alert = StatusAlertCardBlock.model_validate(result.ui_blocks[0])
    assert alert.props.code == "ERROR"


def test_a2_fidelity_check_retries_and_catches_missing_or_invented_criteria() -> None:
    req = ValidatedRequestVersion(
        demande_id=12,
        demande_version_id=2,
        statut="VALIDEE",
        intitule="Ingénieur Data Python",
        lieux=["Alger"],
        missions=["Construire des pipelines ETL fiables"],
        criteres_indispensables=["Python", "SQL"],
        criteres_importants=["Power BI"],
    )
    bad_offer = OffreJSON(
        intitule="Ingénieur Data Python",
        missions=["Construire des pipelines ETL fiables"],
        lieu="Alger",
        qualifications=["Python", "Doctorat en mathématiques exigé"],  # manque SQL + inventé
        conditions="CDI — Temps plein",
    )
    good_offer = OffreJSON(
        intitule="Ingénieur Data Python",
        missions=["Construire des pipelines ETL fiables"],
        lieu="Alger",
        qualifications=["Python", "SQL", "Power BI"],
        conditions="CDI — Temps plein",
    )

    ecarts = check_offer_fidelity(bad_offer, req)
    assert len(ecarts) == 2

    fake_llm = _SequentialStructuredLLM([bad_offer, good_offer])
    result = run_a2_offer_draft_workflow(
        context=_ctx("recruteur", user_id=111),
        demande_id=12,
        data_port=_InMemoryOfferDraftPort(req),
        llm=fake_llm,
    )

    assert result.status == "OK"
    assert result.essais == 2
    assert result.ecarts == []
    assert result.offre is not None
    assert result.open_panel is not None
    assert result.open_panel.panel_id == "offre_detail"


# ---------------------------------------------------------------------------
# A3 — Agent de Recherche Canaux & Cabinets (boucle bornée <= 12, offre anonyme)
# ---------------------------------------------------------------------------


def test_a3_bounded_loop_covers_four_axes_suggests_cabinets_and_emits_card() -> None:
    offre = OffreAnonyme(
        offre_id=77,
        intitule="Architecte Sécurité Cloud",
        secteur="Banque & Assurance",
        seniorite="Senior",
        wilaya="Alger",
        urgence="HAUTE",
        profil_rare=True,
    )
    port = _InMemoryChannelsPort(offre, internal_matches=0)

    result = run_a3_channels_agent(
        context=_ctx("recruteur", user_id=112),
        offre_id=77,
        research_port=port,
    )

    assert result.status == "OK"
    assert result.appels <= MAX_A3_CALLS
    assert result.missing_axes == []
    assert set(port.searched_axes) == {"marche", "secteur", "localisation", "canaux"}
    assert result.use_cabinet is True
    assert len(result.suggested_cabinets) >= 1
    assert result.open_panel is not None
    assert result.open_panel.panel_id == "strategie_diffusion"

    card = ChannelStrategyCardBlock.model_validate(result.ui_blocks[0])
    assert card.props.offre_id == 77
    assert len(card.props.recommended_channels) >= 2


# ---------------------------------------------------------------------------
# Intégration PostgreSQL : persistance des traces dans `ai_run_logs`
# ---------------------------------------------------------------------------


def test_p1_workflows_persist_traces_in_postgres_ai_run_logs() -> None:
    with Session(get_engine()) as session:
        a1_res = run_a1_grill_me_workflow(
            context=_ctx("manager", user_id=901, department_id=1),
            message="Besoin d'un développeur polyvalent avec 4 ans d'expérience à Alger.",
            session=session,
        )
        a8_res = run_a8_synthesis_workflow(
            context=_ctx("drh", user_id=902),
            offre_id=42,
            data_port=_sample_evaluations_with_all_divergences(),
            session=session,
        )
        a2_res = run_a2_offer_draft_workflow(
            context=_ctx("recruteur", user_id=903),
            demande_id=12,
            data_port=_InMemoryOfferDraftPort(
                ValidatedRequestVersion(
                    demande_id=12,
                    demande_version_id=1,
                    statut="VALIDEE",
                    intitule="Ingénieur Data Python",
                    lieux=["Alger"],
                    missions=["Construire des pipelines ETL"],
                    criteres_indispensables=["Python", "SQL"],
                )
            ),
            session=session,
        )
        a3_res = run_a3_channels_agent(
            context=_ctx("recruteur", user_id=904),
            offre_id=77,
            research_port=_InMemoryChannelsPort(
                OffreAnonyme(
                    offre_id=77,
                    intitule="Architecte Sécurité",
                    secteur="Banque",
                    wilaya="Alger",
                    profil_rare=True,
                )
            ),
            session=session,
        )

        a1_logs = get_run_logs(session, a1_res.run_id)
        a8_logs = get_run_logs(session, a8_res.run_id)
        a2_logs = get_run_logs(session, a2_res.run_id)
        a3_logs = get_run_logs(session, a3_res.run_id)

        assert len(a1_logs) == 1
        assert a1_logs[0].assistant == "A1"
        assert len(a8_logs) == 1
        assert a8_logs[0].assistant == "A8"
        assert len(a2_logs) == 1
        assert a2_logs[0].assistant == "A2"
        assert len(a3_logs) == 1
        assert a3_logs[0].assistant == "A3"
