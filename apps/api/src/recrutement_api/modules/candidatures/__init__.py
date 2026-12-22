"""Candidatures rattachées aux offres, pipeline Kanban et présélection."""

from recrutement_api.modules.candidatures.models import CanalSource, StatutCandidature
from recrutement_api.modules.candidatures.service import (
    CandidatureAccessSnapshot,
    CandidatureDecisionSnapshot,
    CandidatureInterviewContext,
    ChannelCandidatureStats,
    get_candidat_id_by_user_id,
    get_candidature_access_snapshot,
    get_candidature_interview_context,
    get_channel_candidature_stats,
    list_candidates_for_decision,
    list_candidature_ids_by_scope,
    sync_candidature_status_from_entretien,
    update_candidature_statuses_from_decision,
)

__all__ = [
    "CanalSource",
    "CandidatureAccessSnapshot",
    "CandidatureDecisionSnapshot",
    "CandidatureInterviewContext",
    "ChannelCandidatureStats",
    "StatutCandidature",
    "get_candidat_id_by_user_id",
    "get_candidature_access_snapshot",
    "get_candidature_interview_context",
    "get_channel_candidature_stats",
    "list_candidates_for_decision",
    "list_candidature_ids_by_scope",
    "sync_candidature_status_from_entretien",
    "update_candidature_statuses_from_decision",
]
