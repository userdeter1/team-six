"""Service métier du module assistant : orchestration LangGraph, conversations, runs et feedback.

Le socle AI-01 exécute un graphe LangGraph de base (nœuds `ctx` -> `socle_reply`) câblé sur :
- `AgentUserContext` injecté uniquement via `config["configurable"]`
- `get_checkpointer()` (prêt pour `interrupt()` / `Command(resume=...)`)
- `LocalRunLogCallbackHandler` écrivant toutes les étapes dans PostgreSQL `ai_run_logs`

Les phases suivantes (AI-06 routeur A0, AI-03 RAG A4, AI-05 couche outils, AI-07 A6, AI-08 A7)
se branchent proprement sur ce socle sans modifier les contrats HTTP ni la persistance.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast
from uuid import uuid4

from fastapi import HTTPException, status
from langchain_core.runnables import RunnableConfig
from pydantic import TypeAdapter
from sqlalchemy import func as sa_func
from sqlmodel import Session, col, select

from recrutement_api.modules.assistant.context import (
    AgentUserContext,
    AssistantCode,
)
from recrutement_api.modules.assistant.dispatcher import (
    SqlModelToolsAdapter,
    build_live_subgraph_dispatcher,
    handle_live_conversational_fallback,
)
from recrutement_api.modules.assistant.graphs.router_graph import (
    EtatRouteur,
    build_a0_router_graph,
)
from recrutement_api.modules.assistant.guards import contains_unsafe_html, strip_unsafe_html
from recrutement_api.modules.assistant.llm import disable_external_tracing
from recrutement_api.modules.assistant.logging_service import (
    LocalRunLogCallbackHandler,
    build_run_log_drawer_block,
    build_run_log_entries,
    get_run_logs,
    record_run_step,
)
from recrutement_api.modules.assistant.models import Conversation, IaFeedback, Message
from recrutement_api.modules.assistant.pending_actions import (
    PendingActionConflictError,
    PendingActionForbiddenError,
    PendingActionNotFoundError,
    approve_pending_action,
    reject_pending_action,
)
from recrutement_api.modules.assistant.schemas import (
    ActionApprovalRequest,
    ActionApprovalResponse,
    AssistantStatus,
    ChatRequest,
    ChatResponse,
    ConversationDetailRead,
    ConversationListRead,
    ConversationMessageRead,
    ConversationSummaryRead,
    FeedbackRequest,
    FeedbackResponse,
    OpenPanelDirective,
    RunDetailResponse,
    StatusAlertCardBlock,
    StatusAlertCardProps,
    UiBlock,
)

_UI_BLOCK_ADAPTER: TypeAdapter[UiBlock] = TypeAdapter(UiBlock)


def _resolve_conversation(
    session: Session,
    context: AgentUserContext,
    request: ChatRequest,
) -> Conversation:
    if request.conversation_id is not None:
        conversation = session.get(Conversation, request.conversation_id)
        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation introuvable.",
            )
        if conversation.user_id != context.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Accès refusé à cette conversation.",
            )
        conversation.updated_at = datetime.now(UTC)
        session.add(conversation)
        session.commit()
        session.refresh(conversation)
        return conversation

    context_type: str | None = None
    context_id: int | None = None
    if request.entretien_id is not None:
        context_type, context_id = "entretien", request.entretien_id
    elif request.candidature_id is not None:
        context_type, context_id = "candidature", request.candidature_id
    elif request.offre_id is not None:
        context_type, context_id = "offre", request.offre_id
    elif request.ecran is not None:
        context_type = request.ecran

    conversation = Conversation(
        thread_id=uuid4().hex,
        user_id=context.user_id,
        user_role=context.role,
        context_type=context_type,
        context_id=context_id,
        title=request.message[:120],
    )
    session.add(conversation)
    session.commit()
    session.refresh(conversation)
    return conversation


def handle_chat(
    session: Session,
    context: AgentUserContext,
    request: ChatRequest,
) -> ChatResponse:
    """Traite un tour de conversation via LangGraph, persiste messages et `ai_run_logs`."""
    disable_external_tracing()
    context.assert_assistant_allowed("A0")

    conversation = _resolve_conversation(session, context, request)
    assert conversation.id is not None  # noqa: S101

    run_id = uuid4().hex
    user_msg = Message(
        conversation_id=conversation.id,
        role_message="user",
        run_id=run_id,
        content_text=request.message,
        content_json={
            "ecran": request.ecran,
            "offre_id": request.offre_id,
            "candidature_id": request.candidature_id,
            "entretien_id": request.entretien_id,
        },
    )
    session.add(user_msg)
    session.commit()

    callback = LocalRunLogCallbackHandler(
        session,
        run_id=run_id,
        user_id=context.user_id,
        assistant="A0",
        conversation_id=conversation.id,
    )
    config: RunnableConfig = {
        "configurable": context.to_langgraph_configurable(conversation.thread_id),
        "callbacks": [callback],
        "recursion_limit": 10,
    }

    dispatcher = build_live_subgraph_dispatcher(
        session,
        run_id=run_id,
        conversation_id=conversation.id,
        thread_id=conversation.thread_id,
    )
    compiled = build_a0_router_graph(
        use_checkpointer=True,
        subgraph_dispatcher=dispatcher,
    )
    result: EtatRouteur = compiled.invoke(
        {
            "message": request.message,
            "ecran": request.ecran,
            "offre_id": request.offre_id,
            "candidature_id": request.candidature_id,
            "entretien_id": request.entretien_id,
        },
        config=config,
    )

    target_assistant: AssistantCode = result.get("target_assistant", "A0")
    reply_status: AssistantStatus = result.get("reply_status", "OK")

    if reply_status == "CLARIFICATION_REQUIRED":
        live_fallback = handle_live_conversational_fallback(
            session,
            context=context,
            message=request.message,
            conversation_id=conversation.id,
            run_id=run_id,
            offre_id=request.offre_id,
            candidature_id=request.candidature_id,
        )
        if live_fallback is not None:
            result = {
                **result,
                "target_assistant": live_fallback.get("target_assistant", target_assistant),
                "reply_status": live_fallback.get("reply_status", "OK"),
                "reply_message": live_fallback.get("reply_message", ""),
                "open_panel": live_fallback.get("open_panel"),
                "ui_blocks": live_fallback.get("ui_blocks", []),
            }
            target_assistant = result.get("target_assistant", target_assistant)
            reply_status = result.get("reply_status", "OK")

    record_run_step(
        session,
        run_id=run_id,
        conversation_id=conversation.id,
        user_id=context.user_id,
        assistant="A0",
        node="a0_routing",
        input_summary={
            "role": context.role,
            "ecran": request.ecran,
            "offre_id": request.offre_id,
        },
        output_summary={
            "intention": result.get("intention"),
            "confiance": result.get("confiance"),
            "target_assistant": target_assistant,
            "status": reply_status,
        },
        duration_ms=int(result.get("latency_ms", 0)),
        status=reply_status,
    )

    logs = get_run_logs(session, run_id)
    run_log_entries = build_run_log_entries(logs)
    drawer_block = build_run_log_drawer_block(run_id, target_assistant, logs)
    routed_blocks: list[UiBlock] = [
        _UI_BLOCK_ADAPTER.validate_python(block)
        for block in result.get("ui_blocks", [])
        if not (isinstance(block, dict) and block.get("type") == "run_log_drawer")
    ]
    ui_blocks: list[UiBlock] = [*routed_blocks, drawer_block]

    raw_panel = result.get("open_panel")
    open_panel = OpenPanelDirective.model_validate(raw_panel) if raw_panel is not None else None
    reply_message = result.get("reply_message", "")
    if reply_message and contains_unsafe_html(reply_message):
        reply_message = strip_unsafe_html(reply_message)

    assistant_msg = Message(
        conversation_id=conversation.id,
        role_message="assistant",
        assistant=target_assistant,
        run_id=run_id,
        content_text=reply_message,
        content_json={
            "status": reply_status,
            "intention": result.get("intention"),
            "confiance": result.get("confiance"),
            "ui_blocks": [block.model_dump(mode="json") for block in ui_blocks],
            "open_panel": open_panel.model_dump(mode="json") if open_panel else None,
        },
    )
    session.add(assistant_msg)
    session.commit()

    return ChatResponse(
        conversation_id=conversation.id,
        run_id=run_id,
        assistant=target_assistant,
        status=reply_status,
        message=reply_message,
        ui_blocks=ui_blocks,
        open_panel=open_panel,
        run_log=run_log_entries,
    )


def handle_action_approval(
    session: Session,
    context: AgentUserContext,
    action_id: str,
    payload: ActionApprovalRequest,
) -> ActionApprovalResponse:
    """Traite la validation/rejet humain sur une `action_en_attente` (`interrupt()`).

    Garantit :
    - Vérification `user.id == action.user_id` et re-vérification RBAC (403 sinon).
    - Idempotence et expiration 15 min (409 Conflict si déjà consommée/annulée/expirée).
    - Zéro écriture métier en cas de refus (`reject`).
    - Journalisation dans `ai_run_logs` et `audit_logs` (`via_ia=True`) sur confirmation.
    """
    disable_external_tracing()
    run_id = uuid4().hex

    try:
        if payload.decision == "approve":
            result = approve_pending_action(
                session,
                context=context,
                action_id=action_id,
                comment=payload.comment,
                adapter=SqlModelToolsAdapter(session),
            )
            record_run_step(
                session,
                run_id=run_id,
                conversation_id=result.action.conversation_id,
                user_id=context.user_id,
                assistant="A6",
                node="action_approval",
                tool_name=result.action.tool_name,
                input_summary={"action_id": action_id, "decision": payload.decision},
                output_summary={
                    "status": "CONFIRMEE",
                    "audit_log_id": result.audit_log_id,
                },
                status="OK",
            )
            return ActionApprovalResponse(
                action_id=action_id,
                status="CONFIRMEE",
                message=f"Action '{result.action.tool_name}' confirmée et exécutée avec succès.",
                run_id=run_id,
                ui_blocks=[],
            )

        action = reject_pending_action(
            session,
            context=context,
            action_id=action_id,
            comment=payload.comment,
        )
        record_run_step(
            session,
            run_id=run_id,
            conversation_id=action.conversation_id,
            user_id=context.user_id,
            assistant="A6",
            node="action_approval",
            tool_name=action.tool_name,
            input_summary={"action_id": action_id, "decision": payload.decision},
            output_summary={"status": "ANNULEE"},
            status="OK",
        )
        return ActionApprovalResponse(
            action_id=action_id,
            status="ANNULEE",
            message=f"Action '{action.tool_name}' annulée. Aucune écriture n'a été effectuée.",
            run_id=run_id,
            ui_blocks=[],
        )
    except PendingActionNotFoundError as exc:
        record_run_step(
            session,
            run_id=run_id,
            conversation_id=None,
            user_id=context.user_id,
            assistant="A6",
            node="action_approval",
            tool_name=f"approve:{action_id}",
            input_summary={"action_id": action_id, "decision": payload.decision},
            output_summary={"status": "NOT_FOUND"},
            status="NOT_FOUND",
        )
        alert = StatusAlertCardBlock(
            props=StatusAlertCardProps(
                code="NOT_FOUND",
                severity="warning",
                title="Action en attente introuvable",
                reason=exc.message,
                recommended_actions=[
                    "Relancer la demande dans le chat pour générer une nouvelle proposition."
                ],
            )
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ActionApprovalResponse(
                action_id=action_id,
                status="NOT_FOUND",
                message=exc.message,
                run_id=run_id,
                ui_blocks=[alert],
            ).model_dump(mode="json"),
        ) from exc
    except PendingActionForbiddenError as exc:
        record_run_step(
            session,
            run_id=run_id,
            conversation_id=None,
            user_id=context.user_id,
            assistant="A6",
            node="action_approval",
            tool_name=f"approve:{action_id}",
            input_summary={"action_id": action_id, "decision": payload.decision},
            output_summary={"status": "FORBIDDEN"},
            status="FORBIDDEN",
            error_message=exc.message,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=exc.message,
        ) from exc
    except PendingActionConflictError as exc:
        record_run_step(
            session,
            run_id=run_id,
            conversation_id=None,
            user_id=context.user_id,
            assistant="A6",
            node="action_approval",
            tool_name=f"approve:{action_id}",
            input_summary={"action_id": action_id, "decision": payload.decision},
            output_summary={"status": exc.current_status},
            status=exc.current_status,
            error_message=exc.message,
        )
        alert = StatusAlertCardBlock(
            props=StatusAlertCardProps(
                code="ERROR",
                severity="warning",
                title="Action déjà traitée ou expirée",
                reason=exc.message,
                recommended_actions=[
                    "Relancer la demande dans le chat si vous souhaitez créer une nouvelle action."
                ],
            )
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=ActionApprovalResponse(
                action_id=action_id,
                status=exc.current_status,
                message=exc.message,
                run_id=run_id,
                ui_blocks=[alert],
            ).model_dump(mode="json"),
        ) from exc


def get_run_detail(
    session: Session,
    context: AgentUserContext,
    run_id: str,
) -> RunDetailResponse:
    """Retourne les traces locales `ai_run_logs` d'un run.

    Contrôle d'accès ABAC : la DRH peut auditer tous les runs (« pourquoi l'IA a proposé ça ») ;
    les autres rôles internes ne consultent que leurs propres exécutions.
    """
    logs = get_run_logs(session, run_id)
    if not logs:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exécution IA introuvable.",
        )

    owner_ids = {row.user_id for row in logs}
    if context.role not in ("drh", "admin") and context.user_id not in owner_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès refusé aux traces d'un autre utilisateur.",
        )

    entries = build_run_log_entries(logs)
    final_status = logs[-1].status
    assistant_code = cast(AssistantCode, logs[0].assistant)
    return RunDetailResponse(
        run_id=run_id,
        conversation_id=logs[0].conversation_id,
        assistant=assistant_code,
        status=final_status,
        total_duration_ms=sum(item.duration_ms for item in entries),
        total_tokens_in=sum(item.tokens_in for item in entries),
        total_tokens_out=sum(item.tokens_out for item in entries),
        steps=entries,
    )


def record_feedback(
    session: Session,
    context: AgentUserContext,
    payload: FeedbackRequest,
) -> FeedbackResponse:
    """Persiste un retour utilisateur 👍/👎 + correction dans `ia_feedback`."""
    conversation = session.get(Conversation, payload.conversation_id)
    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation introuvable.",
        )
    if conversation.user_id != context.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Impossible d'enregistrer un feedback sur la conversation d'un autre utilisateur."
            ),
        )

    if payload.message_id is not None:
        msg = session.get(Message, payload.message_id)
        if msg is None or msg.conversation_id != conversation.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Message introuvable dans cette conversation.",
            )

    feedback = IaFeedback(
        conversation_id=payload.conversation_id,
        message_id=payload.message_id,
        run_id=payload.run_id,
        user_id=context.user_id,
        rating=payload.rating,
        correction=payload.correction,
    )
    session.add(feedback)
    session.commit()
    session.refresh(feedback)
    assert feedback.id is not None  # noqa: S101

    return FeedbackResponse(
        id=feedback.id,
        conversation_id=feedback.conversation_id,
        message_id=feedback.message_id,
        run_id=feedback.run_id,
        rating=payload.rating,
        correction=feedback.correction,
        created_at=feedback.created_at,
    )


def list_user_conversations(
    session: Session,
    context: AgentUserContext,
    *,
    limit: int = 30,
    offset: int = 0,
) -> ConversationListRead:
    """Liste les fils de conversation persistés appartenant à l'utilisateur authentifié."""
    total = int(
        session.exec(
            select(sa_func.count())
            .select_from(Conversation)
            .where(Conversation.user_id == context.user_id)
        ).one()
    )
    convs = session.exec(
        select(Conversation)
        .where(Conversation.user_id == context.user_id)
        .order_by(col(Conversation.updated_at).desc(), col(Conversation.id).desc())
        .limit(limit)
        .offset(offset)
    ).all()

    conv_ids = [int(c.id) for c in convs if c.id is not None]
    msg_counts: dict[int, int] = {}
    if conv_ids:
        count_rows = session.exec(
            select(col(Message.conversation_id), sa_func.count())
            .where(col(Message.conversation_id).in_(conv_ids))
            .group_by(col(Message.conversation_id))
        ).all()
        msg_counts = {int(cid): int(cnt) for cid, cnt in count_rows}

    items = [
        ConversationSummaryRead(
            id=int(conv.id),
            thread_id=conv.thread_id,
            title=conv.title or "Conversation",
            created_at=conv.created_at,
            updated_at=conv.updated_at,
            message_count=msg_counts.get(int(conv.id), 0),
        )
        for conv in convs
        if conv.id is not None
    ]
    return ConversationListRead(items=items, total=total)


def get_user_conversation_detail(
    session: Session,
    context: AgentUserContext,
    conversation_id: int,
) -> ConversationDetailRead:
    """Recharge tous les messages et `ui_blocks[]` d'une conversation utilisateur."""
    conv = session.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation introuvable.",
        )
    if conv.user_id != context.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès refusé à cette conversation.",
        )

    rows = session.exec(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(col(Message.created_at).asc(), col(Message.id).asc())
    ).all()

    messages: list[ConversationMessageRead] = []
    for row in rows:
        if row.id is None:
            continue
        payload = row.content_json if isinstance(row.content_json, dict) else {}
        raw_blocks = payload.get("ui_blocks")
        ui_blocks = raw_blocks if isinstance(raw_blocks, list) else []
        raw_panel = payload.get("open_panel")
        open_panel = raw_panel if isinstance(raw_panel, dict) else None
        raw_status = payload.get("status")
        status_str = str(raw_status) if isinstance(raw_status, str) else None
        messages.append(
            ConversationMessageRead(
                id=row.id,
                role_message=row.role_message,
                assistant=row.assistant,
                run_id=row.run_id,
                content_text=row.content_text,
                ui_blocks=ui_blocks,
                open_panel=open_panel,
                status=status_str,
                created_at=row.created_at,
            )
        )

    assert conv.id is not None  # noqa: S101
    return ConversationDetailRead(
        id=conv.id,
        thread_id=conv.thread_id,
        title=conv.title or "Conversation",
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=messages,
    )


def delete_user_conversation(
    session: Session,
    context: AgentUserContext,
    conversation_id: int,
) -> None:
    """Supprime une conversation appartenant à l'utilisateur authentifié."""
    conv = session.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation introuvable.",
        )
    if conv.user_id != context.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès refusé à cette conversation.",
        )
    session.delete(conv)
    session.commit()
