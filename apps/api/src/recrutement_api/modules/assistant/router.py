"""Routes HTTP du module assistant (100 % Chat-Centric, 5 rôles internes).

Endpoints exposés :
- `POST /api/assistant/chat` : tour conversationnel retournant `ui_blocks[]` + `open_panel`
- `POST /api/assistant/actions/{action_id}/approve` : confirmation / rejet humain (`interrupt()`)
- `GET /api/assistant/runs/{run_id}` : trace locale d'exécution (`ai_run_logs`)
- `POST /api/assistant/feedback` : retour utilisateur 👍/👎 (`ia_feedback`)
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from recrutement_api.core.db import SessionDep
from recrutement_api.core.rate_limit import rate_limit
from recrutement_api.modules.assistant.context import AgentUserContextDep
from recrutement_api.modules.assistant.schemas import (
    ActionApprovalRequest,
    ActionApprovalResponse,
    ChatRequest,
    ChatResponse,
    ConversationDetailRead,
    ConversationListRead,
    FeedbackRequest,
    FeedbackResponse,
    RunDetailResponse,
)
from recrutement_api.modules.assistant.service import (
    delete_user_conversation,
    get_run_detail,
    get_user_conversation_detail,
    handle_action_approval,
    handle_chat,
    list_user_conversations,
    record_feedback,
)

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.post(
    "/chat",
    response_model=ChatResponse,
    dependencies=[Depends(rate_limit("assistant_chat", max_requests=30, window_seconds=60))],
    summary="Envoyer un message à l'assistant IA (5 rôles internes)",
)
def chat(
    payload: ChatRequest,
    context: AgentUserContextDep,
    session: SessionDep,
) -> ChatResponse:
    return handle_chat(session, context, payload)


@router.post(
    "/actions/{action_id}/approve",
    response_model=ActionApprovalResponse,
    dependencies=[Depends(rate_limit("assistant_approve", max_requests=20, window_seconds=60))],
    summary="Confirmer ou refuser une action IA en attente de validation humaine",
)
def approve_action(
    action_id: str,
    payload: ActionApprovalRequest,
    context: AgentUserContextDep,
    session: SessionDep,
) -> ActionApprovalResponse:
    return handle_action_approval(session, context, action_id, payload)


@router.get(
    "/runs/{run_id}",
    response_model=RunDetailResponse,
    dependencies=[Depends(rate_limit("assistant_runs", max_requests=60, window_seconds=60))],
    summary="Consulter les traces locales d'une exécution IA (ai_run_logs)",
)
def read_run(
    run_id: str,
    context: AgentUserContextDep,
    session: SessionDep,
) -> RunDetailResponse:
    return get_run_detail(session, context, run_id)


@router.post(
    "/feedback",
    response_model=FeedbackResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("assistant_feedback", max_requests=30, window_seconds=60))],
    summary="Enregistrer un retour utilisateur 👍/👎 sur une réponse de l'assistant",
)
def create_feedback(
    payload: FeedbackRequest,
    context: AgentUserContextDep,
    session: SessionDep,
) -> FeedbackResponse:
    return record_feedback(session, context, payload)


@router.get(
    "/conversations",
    response_model=ConversationListRead,
    summary="Liste les conversations persistées de l'utilisateur connecté",
)
def read_conversations(
    context: AgentUserContextDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ConversationListRead:
    return list_user_conversations(session, context, limit=limit, offset=offset)


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailRead,
    summary="Recharge une conversation complète avec ses messages et ui_blocks[]",
)
def read_conversation_detail(
    conversation_id: int,
    context: AgentUserContextDep,
    session: SessionDep,
) -> ConversationDetailRead:
    return get_user_conversation_detail(session, context, conversation_id)


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Supprime une conversation appartenant à l'utilisateur connecté",
)
def remove_conversation(
    conversation_id: int,
    context: AgentUserContextDep,
    session: SessionDep,
) -> None:
    delete_user_conversation(session, context, conversation_id)
