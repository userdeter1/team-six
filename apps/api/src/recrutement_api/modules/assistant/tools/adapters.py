"""Adaptateurs (ports DIP) entre la couche outils LangChain et les services Backend.

Permet :
- Un branchement propre vers les `service.py` Backend (offres, candidatures, entretiens,
  évaluations, RAG) sans couplage fort aux modèles ORM.
- L'injection d'un `InMemoryStubToolsAdapter` déterministe dans les tests unitaires.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, cast, runtime_checkable

from langchain_core.runnables import RunnableConfig
from sqlmodel import Session

from recrutement_api.modules.assistant.context import AgentUserContext

CONFIGURABLE_ADAPTER_KEY = "tools_adapter"
CONFIGURABLE_SESSION_KEY = "db_session"


@runtime_checkable
class BackendToolsAdapter(Protocol):
    """Contrat d'accès aux services métier pour les outils Type L et Type A."""

    # --- Type L (Lecture) ---
    def get_criteria(
        self, context: AgentUserContext, *, offre_id: int, session: Session | None = None
    ) -> dict[str, Any]: ...

    def get_skills_to_assess(
        self, context: AgentUserContext, *, offre_id: int, session: Session | None = None
    ) -> dict[str, Any]: ...

    def list_candidates(
        self,
        context: AgentUserContext,
        *,
        offre_id: int,
        statut: str | None = None,
        page: int = 1,
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def find_evaluators(
        self,
        context: AgentUserContext,
        *,
        competence_ids: list[int],
        exclure: list[int] | None = None,
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def get_availability(
        self,
        context: AgentUserContext,
        *,
        user_ids: list[int],
        periode: str,
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def get_candidate_constraints(
        self,
        context: AgentUserContext,
        *,
        candidature_id: int,
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def list_interviews(
        self,
        context: AgentUserContext,
        *,
        evaluateur_id: int | None = None,
        date: str | None = None,
        offre_id: int | None = None,
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def get_my_interview(
        self,
        context: AgentUserContext,
        *,
        entretien_id: int,
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def search_documents(
        self,
        context: AgentUserContext,
        *,
        requete: str,
        filtres: dict[str, Any] | None = None,
        offre_id: int | None = None,
        candidature_id: int | None = None,
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def get_evaluations(
        self,
        context: AgentUserContext,
        *,
        offre_id: int,
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    # --- Type A (Action — exécutées uniquement après confirmation) ---
    def transition_candidate(
        self,
        context: AgentUserContext,
        *,
        candidature_id: int,
        vers: str,
        motif: str,
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def request_manager_opinion(
        self,
        context: AgentUserContext,
        *,
        candidature_ids: list[int],
        question: str,
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def propose_schedule(
        self,
        context: AgentUserContext,
        *,
        planning: list[dict[str, Any]],
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def reschedule_interview(
        self,
        context: AgentUserContext,
        *,
        entretien_id: int,
        nouveau_creneau: str | None = None,
        nouvel_evaluateur_id: int | None = None,
        motif: str = "",
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def cancel_interview(
        self,
        context: AgentUserContext,
        *,
        entretien_id: int,
        motif: str,
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def save_interview_questions(
        self,
        context: AgentUserContext,
        *,
        entretien_id: int,
        questions: list[dict[str, Any]],
        session: Session | None = None,
    ) -> dict[str, Any]: ...

    def declare_unavailability(
        self,
        context: AgentUserContext,
        *,
        date: str,
        motif: str,
        evaluateur_id: int | None = None,
        entretien_ids: list[int] | None = None,
        session: Session | None = None,
    ) -> dict[str, Any]: ...


@dataclass
class InMemoryStubToolsAdapter:
    """Adaptateur en mémoire déterministe pour tests et développement hors DB."""

    executed_actions: list[dict[str, Any]] = field(default_factory=list)
    fail_on_tool: str | None = None

    def _maybe_fail(self, tool_name: str) -> None:
        if self.fail_on_tool == tool_name:
            raise RuntimeError(f"Erreur simulée du service backend pour '{tool_name}'.")

    # --- Lecture (L) ---
    def get_criteria(
        self, context: AgentUserContext, *, offre_id: int, session: Session | None = None
    ) -> dict[str, Any]:
        self._maybe_fail("get_criteria")
        return {
            "offre_id": offre_id,
            "criteres": [
                {
                    "id": 1,
                    "libelle": "SQL / Power BI",
                    "niveau": "INDISPENSABLE",
                    "poids": 5,
                    "evaluable_entretien": True,
                }
            ],
        }

    def get_skills_to_assess(
        self, context: AgentUserContext, *, offre_id: int, session: Session | None = None
    ) -> dict[str, Any]:
        self._maybe_fail("get_skills_to_assess")
        return {
            "offre_id": offre_id,
            "competences": [
                {"id": 1, "libelle": "SQL / Power BI", "niveau_requis": 4},
            ],
        }

    def list_candidates(
        self,
        context: AgentUserContext,
        *,
        offre_id: int,
        statut: str | None = None,
        page: int = 1,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("list_candidates")
        return {
            "offre_id": offre_id,
            "statut": statut,
            "page": page,
            "items": [
                {
                    "candidature_id": 101,
                    "nom": "Amina Boudiaf",
                    "statut": statut or "PRESELECTIONNEE",
                }
            ],
            "total": 1,
        }

    def find_evaluators(
        self,
        context: AgentUserContext,
        *,
        competence_ids: list[int],
        exclure: list[int] | None = None,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("find_evaluators")
        excluded = set(exclure or [])
        candidates = [
            {"user_id": 31, "nom": "Karim Tech", "competence_ids": competence_ids, "niveau": 5},
            {"user_id": 32, "nom": "Nadia Data", "competence_ids": competence_ids, "niveau": 4},
        ]
        return {
            "evaluateurs": [c for c in candidates if c["user_id"] not in excluded],
        }

    def get_availability(
        self,
        context: AgentUserContext,
        *,
        user_ids: list[int],
        periode: str,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("get_availability")
        return {
            "periode": periode,
            "disponibilites": [
                {"user_id": uid, "creneaux": ["2026-12-22T10:00:00Z/2026-12-22T11:00:00Z"]}
                for uid in user_ids
            ],
        }

    def get_candidate_constraints(
        self,
        context: AgentUserContext,
        *,
        candidature_id: int,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("get_candidate_constraints")
        return {
            "candidature_id": candidature_id,
            "preferences": ["Matinée uniquement", "Visioconférence possible"],
        }

    def list_interviews(
        self,
        context: AgentUserContext,
        *,
        evaluateur_id: int | None = None,
        date: str | None = None,
        offre_id: int | None = None,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("list_interviews")
        return {
            "filtres": {"evaluateur_id": evaluateur_id, "date": date, "offre_id": offre_id},
            "entretiens": [
                {
                    "entretien_id": 501,
                    "offre_id": offre_id or 12,
                    "evaluateur_id": evaluateur_id or 31,
                    "date": date or "2026-12-22T10:00:00Z",
                    "statut": "PLANIFIE",
                }
            ],
        }

    def get_my_interview(
        self,
        context: AgentUserContext,
        *,
        entretien_id: int,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("get_my_interview")
        return {
            "entretien_id": entretien_id,
            "evaluateur_id": context.user_id,
            "candidat": "Amina Boudiaf",
            "criteres_assignes": ["SQL / Power BI", "Secteur bancaire"],
        }

    def search_documents(
        self,
        context: AgentUserContext,
        *,
        requete: str,
        filtres: dict[str, Any] | None = None,
        offre_id: int | None = None,
        candidature_id: int | None = None,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("search_documents")
        return {
            "requete": requete,
            "offre_id": offre_id,
            "candidature_id": candidature_id,
            "filtres": filtres or {},
            "passages": [
                {
                    "document_id": 701,
                    "extrait": "4 ans d'expérience Power BI en banque.",
                    "score": 0.91,
                }
            ],
        }

    def get_evaluations(
        self,
        context: AgentUserContext,
        *,
        offre_id: int,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("get_evaluations")
        return {
            "offre_id": offre_id,
            "evaluations": [
                {
                    "candidature_id": 101,
                    "evaluateur_id": 31,
                    "note_globale": 4.5,
                    "statut": "SOUMISE",
                }
            ],
        }

    # --- Action (A) ---
    def transition_candidate(
        self,
        context: AgentUserContext,
        *,
        candidature_id: int,
        vers: str,
        motif: str,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("transition_candidate")
        record = {
            "tool": "transition_candidate",
            "candidature_id": candidature_id,
            "vers": vers,
            "motif": motif,
            "actor_id": context.user_id,
        }
        self.executed_actions.append(record)
        return {"candidature_id": candidature_id, "nouveau_statut": vers, "motif": motif}

    def request_manager_opinion(
        self,
        context: AgentUserContext,
        *,
        candidature_ids: list[int],
        question: str,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("request_manager_opinion")
        record = {
            "tool": "request_manager_opinion",
            "candidature_ids": candidature_ids,
            "question": question,
            "actor_id": context.user_id,
        }
        self.executed_actions.append(record)
        return {
            "demande_avis_id": 9001,
            "candidature_ids": candidature_ids,
            "question": question,
            "statut": "ENVOYEE",
        }

    def propose_schedule(
        self,
        context: AgentUserContext,
        *,
        planning: list[dict[str, Any]],
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("propose_schedule")
        record = {
            "tool": "propose_schedule",
            "planning": planning,
            "actor_id": context.user_id,
        }
        self.executed_actions.append(record)
        return {"entretiens_proposes": len(planning), "statut": "PROPOSE", "planning": planning}

    def reschedule_interview(
        self,
        context: AgentUserContext,
        *,
        entretien_id: int,
        nouveau_creneau: str | None = None,
        nouvel_evaluateur_id: int | None = None,
        motif: str = "",
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("reschedule_interview")
        record = {
            "tool": "reschedule_interview",
            "entretien_id": entretien_id,
            "nouveau_creneau": nouveau_creneau,
            "nouvel_evaluateur_id": nouvel_evaluateur_id,
            "motif": motif,
            "actor_id": context.user_id,
        }
        self.executed_actions.append(record)
        return {
            "entretien_id": entretien_id,
            "nouveau_creneau": nouveau_creneau,
            "nouvel_evaluateur_id": nouvel_evaluateur_id,
            "statut": "REPROGRAMME",
        }

    def cancel_interview(
        self,
        context: AgentUserContext,
        *,
        entretien_id: int,
        motif: str,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("cancel_interview")
        record = {
            "tool": "cancel_interview",
            "entretien_id": entretien_id,
            "motif": motif,
            "actor_id": context.user_id,
        }
        self.executed_actions.append(record)
        return {"entretien_id": entretien_id, "motif": motif, "statut": "ANNULE"}

    def save_interview_questions(
        self,
        context: AgentUserContext,
        *,
        entretien_id: int,
        questions: list[dict[str, Any]],
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("save_interview_questions")
        record = {
            "tool": "save_interview_questions",
            "entretien_id": entretien_id,
            "questions": questions,
            "actor_id": context.user_id,
        }
        self.executed_actions.append(record)
        return {
            "entretien_id": entretien_id,
            "questions_count": len(questions),
            "statut": "BROUILLON_ENREGISTRE",
        }

    def declare_unavailability(
        self,
        context: AgentUserContext,
        *,
        date: str,
        motif: str,
        evaluateur_id: int | None = None,
        entretien_ids: list[int] | None = None,
        session: Session | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail("declare_unavailability")
        target_eval = evaluateur_id or context.user_id
        ids = list(entretien_ids or [])
        record = {
            "tool": "declare_unavailability",
            "evaluateur_id": target_eval,
            "date": date,
            "motif": motif,
            "entretien_ids": ids,
            "actor_id": context.user_id,
        }
        self.executed_actions.append(record)
        return {
            "evaluateur_id": target_eval,
            "date": date,
            "motif": motif,
            "entretiens_impactes": ids,
            "statut": "REPORT_A_TRAITER",
        }


_DEFAULT_ADAPTER: BackendToolsAdapter = InMemoryStubToolsAdapter()


def get_default_tools_adapter() -> BackendToolsAdapter:
    return _DEFAULT_ADAPTER


def resolve_tools_adapter(config: RunnableConfig | None) -> BackendToolsAdapter:
    """Résout l'adaptateur injecté dans `config["configurable"]`, sinon l'adaptateur par défaut."""
    if config:
        configurable = config.get("configurable") or {}
        adapter = configurable.get(CONFIGURABLE_ADAPTER_KEY)
        if adapter is not None:
            return cast(BackendToolsAdapter, adapter)
    return get_default_tools_adapter()


def resolve_db_session(config: RunnableConfig | None) -> Session | None:
    """Résout la session SQLModel optionnelle injectée dans `config["configurable"]`."""
    if config:
        configurable = config.get("configurable") or {}
        session = configurable.get(CONFIGURABLE_SESSION_KEY)
        if isinstance(session, Session):
            return session
    return None
