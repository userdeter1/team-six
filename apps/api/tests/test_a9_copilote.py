"""Tests complets de l'assistant A9 — Copilote Évaluateur Opérationnel (AI-04, #24).

Couvre tous les critères d'acceptation :
- Accès strictement refusé (`FORBIDDEN` + `status_alert_card`) si l'évaluateur n'est pas assigné,
  si son affectation est révoquée ou soumise, si l'entretien est annulé ou si la campagne est close.
- Cloisonnement ABAC : `search_documents` ne conserve strictement que le `candidature_id` ciblé.
- Parcours 1 : questions par compétence (`TECHNIQUE` / `RAISONNEMENT` / `MISE_EN_SITUATION`)
  avec extraits CV vérifiés dans `interview_questions_card` + rejet des citations hallucinées.
- Fonction réutilisable `generate_interview_questions(...)` directement appelable par A7 (AI-08).
- Parcours 2 : mise en forme des notes brutes avec `note proposée = 0` (champ `note` absent du
  schéma `GrilleBrouillon` + suppression de toute suggestion textuelle de note + brouillon seul).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, ValidationError
from sqlmodel import Session

from recrutement_api.modules.assistant.context import AgentUserContext
from recrutement_api.modules.assistant.graphs.questions_workflow import (
    CritereAssigne,
    CritereQuestionsPlan,
    FichePreparation,
    GrilleBrouillon,
    InterviewAccessRecord,
    ObservationCritere,
    PassageCV,
    QuestionCitationLLM,
    QuestionGeneree,
    generate_interview_questions,
    run_a9_evaluation_draft_workflow,
    run_a9_preparation_workflow,
)
from recrutement_api.modules.assistant.schemas import (
    InterviewQuestionsCardBlock,
    StatusAlertCardBlock,
)


def _ctx(role: Any = "evaluateur", user_id: int = 51) -> AgentUserContext:
    return AgentUserContext(
        user_id=user_id,
        role=role,
        department_id=2,
        email=f"{role}-{user_id}@doxa.dz",
        jwt_or_session="test-jwt-token",
    )


def _sample_criteres() -> list[CritereAssigne]:
    return [
        CritereAssigne(
            critere_id=10,
            libelle="Power BI & DAX",
            categorie="TECHNIQUE",
            niveau_requis="INDISPENSABLE",
        ),
        CritereAssigne(
            critere_id=11,
            libelle="Modélisation SQL bancaire",
            categorie="TECHNIQUE",
            niveau_requis="IMPORTANT",
        ),
    ]


def _sample_record(
    *,
    is_assigned: bool = True,
    assignment_status: str | None = "ASSIGNEE",
    entretien_statut: str = "CONFIRME",
    campaign_closed: bool = False,
    target_evaluator_id: int = 51,
) -> InterviewAccessRecord:
    return InterviewAccessRecord(
        entretien_id=77,
        candidature_id=205,
        candidate_label="Amina Boudiaf",
        offre_id=12,
        target_evaluator_id=target_evaluator_id,
        is_assigned=is_assigned,
        assignment_status=assignment_status,
        entretien_statut=entretien_statut,
        campaign_closed=campaign_closed,
        criteres_assignes=_sample_criteres(),
    )


def _sample_passages() -> list[PassageCV]:
    return [
        PassageCV(
            document_id=901,
            chunk_id=3001,
            candidature_id=205,
            contenu=(
                "Data Analyst senior en banque (4 ans) : conception de tableaux de bord "
                "Power BI & DAX pour le suivi du risque crédit et reporting réglementaire."
            ),
            canal_source="CV",
            section="Expériences",
            page_start=1,
        ),
        PassageCV(
            document_id=901,
            chunk_id=3002,
            candidature_id=205,
            contenu=(
                "Modélisation SQL bancaire sur PostgreSQL (entrepôt de données clients, "
                "optimisation de requêtes analytiques et contrôle qualité)."
            ),
            canal_source="CV",
            section="Compétences techniques",
            page_start=2,
        ),
    ]


class _FakeStructuredRunnable:
    def __init__(self, output: BaseModel) -> None:
        self._output = output
        self.calls: list[Sequence[BaseMessage]] = []

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        self.calls.append(input)
        return self._output


class _FakeStructuredLLM:
    def __init__(self, output: BaseModel) -> None:
        self.runnable = _FakeStructuredRunnable(output)

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Any:
        return self.runnable


# ---------------------------------------------------------------------------
# 1. Contrôle d'accès strict (non assigné, révoqué, soumis, annulé, campagne close)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("record_kwargs", "expected_fragment"),
    [
        ({"is_assigned": False, "assignment_status": None}, "non assigné"),
        ({"campaign_closed": True}, "campagne close"),
        ({"assignment_status": "REVOQUEE"}, "révoquée"),
        ({"assignment_status": "SOUMISE"}, "soumise"),
        ({"entretien_statut": "ANNULE"}, "annulé"),
    ],
)
def test_preparation_strictly_refuses_forbidden_access(
    record_kwargs: dict[str, Any],
    expected_fragment: str,
) -> None:
    docs_called = False

    def _resolver(
        session: Session | None,
        context: AgentUserContext,
        entretien_id: int,
        target_evaluator_id: int,
    ) -> InterviewAccessRecord:
        return _sample_record(**record_kwargs)

    def _docs(
        session: Session | None,
        context: AgentUserContext,
        candidature_id: int,
        criteres: Sequence[CritereAssigne],
    ) -> list[PassageCV]:
        nonlocal docs_called
        docs_called = True
        return _sample_passages()

    result = run_a9_preparation_workflow(
        context=_ctx("evaluateur", user_id=51),
        entretien_id=77,
        interview_resolver=_resolver,
        documents_resolver=_docs,
    )

    assert result.status == "FORBIDDEN"
    assert expected_fragment in result.message.lower()
    assert docs_called is False
    alert = StatusAlertCardBlock.model_validate(result.ui_blocks[0])
    assert alert.props.code == "FORBIDDEN"


def test_preparation_refuses_unauthorized_role_and_missing_interview() -> None:
    result_role = run_a9_preparation_workflow(
        context=_ctx("recruteur", user_id=10),
        entretien_id=77,
        interview_resolver=lambda s, c, eid, tid: _sample_record(),
    )
    assert result_role.status == "FORBIDDEN"

    result_missing = run_a9_preparation_workflow(
        context=_ctx("evaluateur", user_id=51),
        entretien_id=999,
        interview_resolver=lambda s, c, eid, tid: None,
    )
    assert result_missing.status == "NOT_FOUND"
    alert = StatusAlertCardBlock.model_validate(result_missing.ui_blocks[0])
    assert alert.props.code == "NOT_FOUND"


# ---------------------------------------------------------------------------
# 2. Parcours 1 : Questions ciblées, catégories, grounding CV & cloisonnement ABAC
# ---------------------------------------------------------------------------


def test_preparation_generates_grounded_questions_and_valid_ui_card() -> None:
    llm_fiche = FichePreparation(
        resume_candidat="Amina Boudiaf dispose de 4 ans d'expérience Power BI et SQL en banque.",
        criteres=[
            CritereQuestionsPlan(
                critere_id=10,
                competence="Power BI & DAX",
                questions=[
                    QuestionGeneree(
                        category="TECHNIQUE",
                        question=(
                            "Comment avez-vous optimisé vos mesures DAX "
                            "sur le suivi du risque crédit ?"
                        ),
                        expected_signal=(
                            "Utilisation de variables VAR, contexte de filtre maîtrisé."
                        ),
                        citation=QuestionCitationLLM(
                            document_id=901,
                            chunk_id=3001,
                            extrait=(
                                "tableaux de bord Power BI & DAX pour le suivi du risque crédit"
                            ),
                            canal_source="CV",
                        ),
                    ),
                    QuestionGeneree(
                        category="RAISONNEMENT",
                        question="Comment choisissez-vous entre calcul en base SQL et mesure DAX ?",
                        expected_signal="Arbitrage volumétrie, latence et maintenabilité.",
                        citation=QuestionCitationLLM(
                            document_id=901,
                            chunk_id=3001,
                            extrait="reporting réglementaire",
                            canal_source="CV",
                        ),
                    ),
                    QuestionGeneree(
                        category="MISE_EN_SITUATION",
                        question=(
                            "Un rapport réglementaire affiche un écart de 2 % "
                            "avant comité : quelle démarche ?"
                        ),
                        expected_signal="Traçabilité source-à-cible, vérification des jointures.",
                        # Citation hallucinée volontairement -> retirée par le grounding code
                        citation=QuestionCitationLLM(
                            document_id=999,
                            extrait="Extrait complètement inventé inexistant dans le CV",
                            canal_source="CV",
                        ),
                    ),
                ],
            ),
            # Critère hors périmètre inventé par le LLM -> doit être ignoré
            CritereQuestionsPlan(
                critere_id=999,
                competence="Critère inventé",
                questions=[
                    QuestionGeneree(
                        category="TECHNIQUE",
                        question="Question 1 hors périmètre ?",
                        expected_signal="Signal 1",
                    ),
                    QuestionGeneree(
                        category="RAISONNEMENT",
                        question="Question 2 hors périmètre ?",
                        expected_signal="Signal 2",
                    ),
                    QuestionGeneree(
                        category="MISE_EN_SITUATION",
                        question="Question 3 hors périmètre ?",
                        expected_signal="Signal 3",
                    ),
                ],
            ),
        ],
        points_vigilance=["Vérifier l'autonomie sur les modèles tabulaires volumineux."],
    )
    fake_llm = _FakeStructuredLLM(llm_fiche)

    # Inclut un passage d'un AUTRE candidat (candidature_id=999) pour tester le filtre ABAC t2
    mixed_passages = [
        *_sample_passages(),
        PassageCV(
            document_id=999,
            chunk_id=9999,
            candidature_id=999,
            contenu="CV confidentiel d'un autre candidat qui ne doit JAMAIS fuiter.",
            canal_source="CV",
        ),
    ]

    result = run_a9_preparation_workflow(
        context=_ctx("evaluateur", user_id=51),
        entretien_id=77,
        llm=fake_llm,
        interview_resolver=lambda s, c, eid, tid: _sample_record(),
        documents_resolver=lambda s, c, cid, crits: mixed_passages,
    )

    assert result.status == "OK"
    assert result.candidature_id == 205
    assert result.fiche is not None

    # Le critère inventé #999 a été écarté et la citation hallucinée retirée
    assert [plan.critere_id for plan in result.fiche.criteres] == [10]
    assert any("999" in w for w in result.warnings)
    assert any("non vérifiée" in w.lower() for w in result.warnings)

    # Le passage confidentiel du candidat #999 n'a jamais été envoyé au LLM
    prompt_sent = str(fake_llm.runnable.calls[0])
    assert "autre candidat qui ne doit JAMAIS fuiter" not in prompt_sent

    # Validation stricte du contrat UI `interview_questions_card`
    card = InterviewQuestionsCardBlock.model_validate(result.ui_blocks[0])
    assert card.type == "interview_questions_card"
    assert card.props.entretien_id == 77
    assert card.props.candidature_id == 205
    categories = {g.category for g in card.props.groups}
    assert categories == {"TECHNIQUE", "RAISONNEMENT", "MISE_EN_SITUATION"}

    # Les 2 citations valides sont présentes, la 3ème (hallucinée) a été nettoyée à None
    tech_item = next(g for g in card.props.groups if g.category == "TECHNIQUE").questions[0]
    assert tech_item.source_citation is not None
    assert tech_item.source_citation.document_id == 901
    assert tech_item.source_citation.open_panel is not None
    assert tech_item.source_citation.open_panel.params["candidature_id"] == 205

    sit_item = next(g for g in card.props.groups if g.category == "MISE_EN_SITUATION").questions[0]
    assert sit_item.source_citation is None


# ---------------------------------------------------------------------------
# 3. Fonction réutilisable `generate_interview_questions(...)` pour A7 (AI-08)
# ---------------------------------------------------------------------------


def test_generate_interview_questions_reusable_from_a7_workflow() -> None:
    saved_calls: list[dict[str, Any]] = []

    def _saver(
        session: Session | None,
        context: AgentUserContext,
        entretien_id: int,
        target_evaluator_id: int,
        questions_payload: list[dict[str, Any]],
    ) -> bool:
        saved_calls.append(
            {
                "entretien_id": entretien_id,
                "evaluator_id": target_evaluator_id,
                "groups_count": len(questions_payload),
            }
        )
        return True

    # Invoqué par `evaluateur_interne` (A7 post-validation) pour l'évaluateur #51
    result = generate_interview_questions(
        context=_ctx("evaluateur_interne", user_id=20),
        entretien_id=77,
        evaluator_id=51,
        persist_preparation=True,
        interview_resolver=lambda s, c, eid, tid: _sample_record(target_evaluator_id=tid),
        documents_resolver=lambda s, c, cid, crits: _sample_passages(),
        preparation_saver=_saver,
    )

    assert result.status == "OK"
    assert result.saved_preparation is True
    assert len(saved_calls) == 1
    assert saved_calls[0]["entretien_id"] == 77
    assert saved_calls[0]["evaluator_id"] == 51
    assert saved_calls[0]["groups_count"] == 6  # 2 critères x 3 catégories

    card = InterviewQuestionsCardBlock.model_validate(result.ui_blocks[0])
    assert card.type == "interview_questions_card"


# ---------------------------------------------------------------------------
# 4. Parcours 2 : Mise en forme des notes brutes — `note proposée = 0`
# ---------------------------------------------------------------------------


def test_grille_brouillon_schema_strictly_forbids_note_field() -> None:
    # Vérifie que le schéma Pydantic de sortie LLM rejette tout champ `note` ou `score`
    assert "note" not in ObservationCritere.model_fields
    assert "score" not in ObservationCritere.model_fields
    assert "recommandation" not in GrilleBrouillon.model_fields

    with pytest.raises(ValidationError):
        ObservationCritere.model_validate(
            {
                "critere_id": 10,
                "critere_libelle": "Power BI & DAX",
                "observation": "Très bonne maîtrise",
                "note": 5,
            }
        )


def test_evaluation_draft_workflow_sanitizes_score_text_and_saves_draft_only() -> None:
    llm_brouillon = GrilleBrouillon(
        observations=[
            ObservationCritere(
                critere_id=10,
                critere_libelle="Power BI & DAX",
                observation=(
                    "Maîtrise solide de DAX sur des modèles bancaires. Note suggérée : 5/5."
                ),
            ),
            # Critère non assigné -> doit être retiré
            ObservationCritere(
                critere_id=888,
                critere_libelle="Critère inconnu",
                observation="Ne doit pas apparaître.",
            ),
        ],
        appreciation_generale="Candidat structuré. Je propose la note de 4/5.",
        points_a_completer=[],
    )
    fake_llm = _FakeStructuredLLM(llm_brouillon)
    saved_drafts: list[GrilleBrouillon] = []

    def _draft_saver(
        session: Session | None,
        context: AgentUserContext,
        entretien_id: int,
        brouillon: GrilleBrouillon,
    ) -> bool:
        saved_drafts.append(brouillon)
        return True

    result = run_a9_evaluation_draft_workflow(
        context=_ctx("evaluateur", user_id=51),
        entretien_id=77,
        notes_brutes="Très à l'aise sur DAX et les modèles Power BI bancaires.",
        llm=fake_llm,
        interview_resolver=lambda s, c, eid, tid: _sample_record(),
        draft_saver=_draft_saver,
    )

    assert result.status == "OK"
    assert result.saved_draft is True
    assert result.brouillon is not None
    assert len(saved_drafts) == 1

    # Seul le critère assigné #10 est conservé ; #11 non abordé passe dans points_a_completer
    assert [obs.critere_id for obs in result.brouillon.observations] == [10]
    assert "Modélisation SQL bancaire" in result.brouillon.points_a_completer

    # Zéro suggestion de note chiffrée conservée (`note proposée = 0`)
    obs_text = result.brouillon.observations[0].observation
    assert "5/5" not in obs_text
    assert result.brouillon.appreciation_generale is not None
    assert "4/5" not in result.brouillon.appreciation_generale
    assert any("note chiffrée" in w.lower() for w in result.warnings)


def test_evaluation_draft_workflow_blocks_closed_campaign_with_zero_writes() -> None:
    saved = False

    def _draft_saver(
        session: Session | None,
        context: AgentUserContext,
        entretien_id: int,
        brouillon: GrilleBrouillon,
    ) -> bool:
        nonlocal saved
        saved = True
        return True

    result = run_a9_evaluation_draft_workflow(
        context=_ctx("evaluateur", user_id=51),
        entretien_id=77,
        notes_brutes="Notes tardives après clôture.",
        interview_resolver=lambda s, c, eid, tid: _sample_record(campaign_closed=True),
        draft_saver=_draft_saver,
    )

    assert result.status == "FORBIDDEN"
    assert saved is False
    alert = StatusAlertCardBlock.model_validate(result.ui_blocks[0])
    assert alert.props.code == "FORBIDDEN"
