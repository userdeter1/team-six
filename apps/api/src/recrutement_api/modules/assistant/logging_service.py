"""Observabilité locale des exécutions IA (`ai_run_logs`) — zéro service externe.

Remplace LangSmith (interdit par l'audit Doxa pour protéger la confidentialité des CV) :
- `LocalRunLogCallbackHandler` écoute les événements LangChain/LangGraph (nœuds, LLM, outils)
  et persiste chaque étape dans la table PostgreSQL `ai_run_logs`.
- Les secrets (`jwt`, `authorization`, `api_key`, `password`, `token`) sont systématiquement
  masqués avant écriture.
- Expose les entrées au Frontend via `RunLogEntry` et `RunLogDrawerBlock`.
"""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from typing import Any, cast
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from sqlmodel import Session, col, select

from recrutement_api.modules.assistant.context import AssistantCode
from recrutement_api.modules.assistant.models import AiRunLog
from recrutement_api.modules.assistant.schemas import (
    RunLogDrawerBlock,
    RunLogDrawerProps,
    RunLogEntry,
)

_SENSITIVE_KEY_MARKERS: tuple[str, ...] = (
    "jwt",
    "token",
    "secret",
    "password",
    "authorization",
    "api_key",
    "apikey",
    "cookie",
    "bearer",
    "credential",
    "private_key",
    "resend",
    "smtp_pass",
)
_REDACTED = "[REDACTED]"
_SECRET_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]{12,}", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"),
    re.compile(r"\bre_[A-Za-z0-9_\-]{12,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{8,}\b"),
)


def _redact_string_secrets(raw: str) -> str:
    cleaned = raw
    for pattern in _SECRET_VALUE_PATTERNS:
        cleaned = pattern.sub(_REDACTED, cleaned)
    return cleaned


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(marker in lowered for marker in _SENSITIVE_KEY_MARKERS)


def _sanitize_value(value: Any, *, max_chars: int = 400, depth: int = 0) -> Any:
    if depth > 4:
        return "[TRUNCATED]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        safe = _redact_string_secrets(value)
        return safe if len(safe) <= max_chars else f"{safe[:max_chars]}…"
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= 20:
                result["_truncated"] = True
                break
            key_str = str(k)
            if _is_sensitive_key(key_str):
                result[key_str] = _REDACTED
            else:
                result[key_str] = _sanitize_value(v, max_chars=max_chars, depth=depth + 1)
        return result
    if isinstance(value, (list, tuple, set)):
        items = list(value)[:15]
        return [_sanitize_value(item, max_chars=max_chars, depth=depth + 1) for item in items]
    text = repr(value)
    return text if len(text) <= max_chars else f"{text[:max_chars]}…"


def summarize_payload(value: Any, *, max_chars: int = 400) -> dict[str, Any]:
    """Produit un résumé JSONB sûr et borné, sans jamais exposer de secret ou JWT."""
    sanitized = _sanitize_value(value, max_chars=max_chars)
    if isinstance(sanitized, dict):
        return sanitized
    return {"value": sanitized}


def _extract_token_usage(response: LLMResult) -> tuple[int, int]:
    """Extrait `(tokens_in, tokens_out)` depuis les métadonnées LangChain/OpenAI."""
    tokens_in = 0
    tokens_out = 0

    if isinstance(response.llm_output, dict):
        usage = response.llm_output.get("token_usage") or response.llm_output.get("usage")
        if isinstance(usage, dict):
            tokens_in = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
            tokens_out = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
            if tokens_in or tokens_out:
                return tokens_in, tokens_out

    for gen_list in response.generations:
        for gen in gen_list:
            if isinstance(gen, ChatGeneration):
                usage_meta = getattr(gen.message, "usage_metadata", None)
                if isinstance(usage_meta, dict):
                    tokens_in += int(usage_meta.get("input_tokens") or 0)
                    tokens_out += int(usage_meta.get("output_tokens") or 0)

    return tokens_in, tokens_out


def record_run_step(
    session: Session,
    *,
    run_id: str,
    conversation_id: int | None,
    user_id: int,
    assistant: AssistantCode,
    node: str,
    tool_name: str | None = None,
    input_summary: dict[str, Any] | None = None,
    output_summary: dict[str, Any] | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    duration_ms: int = 0,
    status: str = "OK",
    error_message: str | None = None,
    commit: bool = True,
) -> AiRunLog:
    """Enregistre une étape d'exécution dans la table PostgreSQL `ai_run_logs`."""
    entry = AiRunLog(
        run_id=run_id,
        conversation_id=conversation_id,
        user_id=user_id,
        assistant=assistant,
        node=node[:64],
        tool_name=tool_name[:128] if tool_name else None,
        input_summary=summarize_payload(input_summary) if input_summary is not None else None,
        output_summary=summarize_payload(output_summary) if output_summary is not None else None,
        tokens_in=max(0, tokens_in),
        tokens_out=max(0, tokens_out),
        duration_ms=max(0, duration_ms),
        status=status[:32],
        error_message=error_message[:2000] if error_message else None,
    )
    session.add(entry)
    if commit:
        session.commit()
        session.refresh(entry)
    else:
        session.flush()
    return entry


def get_run_logs(session: Session, run_id: str) -> list[AiRunLog]:
    """Charge chronologiquement toutes les étapes persistées pour un `run_id`."""
    statement = (
        select(AiRunLog)
        .where(AiRunLog.run_id == run_id)
        .order_by(col(AiRunLog.created_at), col(AiRunLog.id))
    )
    return list(session.exec(statement).all())


def build_run_log_entries(logs: Sequence[AiRunLog]) -> list[RunLogEntry]:
    """Convertit les lignes ORM `AiRunLog` en contrats Pydantic `RunLogEntry`."""
    entries: list[RunLogEntry] = []
    for row in logs:
        entries.append(
            RunLogEntry(
                id=row.id,
                run_id=row.run_id,
                assistant=cast(AssistantCode, row.assistant),
                node=row.node,
                tool_name=row.tool_name,
                input_summary=row.input_summary,
                output_summary=row.output_summary,
                tokens_in=row.tokens_in,
                tokens_out=row.tokens_out,
                duration_ms=row.duration_ms,
                status=row.status,
                error_message=row.error_message,
                created_at=row.created_at,
            )
        )
    return entries


def build_run_log_drawer_block(
    run_id: str, assistant: AssistantCode, logs: Sequence[AiRunLog]
) -> RunLogDrawerBlock:
    """Construit le bloc UI `run_log_drawer` exposé au JSON Renderer Frontend."""
    entries = build_run_log_entries(logs)
    return RunLogDrawerBlock(
        props=RunLogDrawerProps(
            run_id=run_id,
            assistant=assistant,
            total_duration_ms=sum(item.duration_ms for item in entries),
            total_tokens_in=sum(item.tokens_in for item in entries),
            total_tokens_out=sum(item.tokens_out for item in entries),
            steps=entries,
        )
    )


class LocalRunLogCallbackHandler(BaseCallbackHandler):
    """Callback LangChain/LangGraph écrivant les traces localement dans `ai_run_logs`.

    Capture automatiquement :
    - Les nœuds LangGraph (via `metadata["langgraph_node"]`)
    - Les appels LLM (`on_chat_model_start` / `on_llm_start` -> `on_llm_end` / `on_llm_error`)
    - Les appels d'outils (`on_tool_start` -> `on_tool_end` / `on_tool_error`)
    """

    def __init__(
        self,
        session: Session,
        *,
        run_id: str,
        user_id: int,
        assistant: AssistantCode = "A0",
        conversation_id: int | None = None,
    ) -> None:
        super().__init__()
        self._session = session
        self._run_id = run_id
        self._user_id = user_id
        self._assistant: AssistantCode = assistant
        self._conversation_id = conversation_id
        self._active: dict[UUID, tuple[float, str, str | None, dict[str, Any]]] = {}

    def _elapsed_ms(self, started_at: float) -> int:
        return max(0, int((time.perf_counter() - started_at) * 1000))

    # --- LangGraph nodes (chain callbacks filtered by langgraph_node metadata) ---

    def on_chain_start(
        self,
        serialized: dict[str, Any] | None,
        inputs: dict[str, Any],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        node_name = metadata.get("langgraph_node") if isinstance(metadata, dict) else None
        if not isinstance(node_name, str) or not node_name:
            return
        self._active[run_id] = (
            time.perf_counter(),
            node_name,
            None,
            summarize_payload(inputs),
        )

    def on_chain_end(
        self,
        outputs: dict[str, Any],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        state = self._active.pop(run_id, None)
        if state is None:
            return
        started_at, node_name, tool_name, input_summary = state
        record_run_step(
            self._session,
            run_id=self._run_id,
            conversation_id=self._conversation_id,
            user_id=self._user_id,
            assistant=self._assistant,
            node=node_name,
            tool_name=tool_name,
            input_summary=input_summary,
            output_summary=summarize_payload(outputs),
            duration_ms=self._elapsed_ms(started_at),
            status="OK",
        )

    def on_chain_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        state = self._active.pop(run_id, None)
        if state is None:
            return
        started_at, node_name, tool_name, input_summary = state
        record_run_step(
            self._session,
            run_id=self._run_id,
            conversation_id=self._conversation_id,
            user_id=self._user_id,
            assistant=self._assistant,
            node=node_name,
            tool_name=tool_name,
            input_summary=input_summary,
            duration_ms=self._elapsed_ms(started_at),
            status="ERROR",
            error_message=str(error),
        )

    # --- LLM / ChatModel callbacks ---

    def on_chat_model_start(
        self,
        serialized: dict[str, Any] | None,
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        node_name = "llm"
        if isinstance(metadata, dict) and isinstance(metadata.get("langgraph_node"), str):
            node_name = f"{metadata['langgraph_node']}:llm"
        message_count = sum(len(batch) for batch in messages)
        self._active[run_id] = (
            time.perf_counter(),
            node_name,
            None,
            {"message_count": message_count},
        )

    def on_llm_start(
        self,
        serialized: dict[str, Any] | None,
        prompts: list[str],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        node_name = "llm"
        if isinstance(metadata, dict) and isinstance(metadata.get("langgraph_node"), str):
            node_name = f"{metadata['langgraph_node']}:llm"
        self._active[run_id] = (
            time.perf_counter(),
            node_name,
            None,
            {"prompt_count": len(prompts)},
        )

    def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        state = self._active.pop(run_id, None)
        started_at, node_name, _, input_summary = (
            state if state is not None else (time.perf_counter(), "llm", None, {})
        )
        tokens_in, tokens_out = _extract_token_usage(response)
        preview = ""
        if response.generations and response.generations[0]:
            preview = response.generations[0][0].text
        record_run_step(
            self._session,
            run_id=self._run_id,
            conversation_id=self._conversation_id,
            user_id=self._user_id,
            assistant=self._assistant,
            node=node_name,
            input_summary=input_summary,
            output_summary=summarize_payload({"preview": preview}),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            duration_ms=self._elapsed_ms(started_at),
            status="OK",
        )

    def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        state = self._active.pop(run_id, None)
        started_at, node_name, _, input_summary = (
            state if state is not None else (time.perf_counter(), "llm", None, {})
        )
        record_run_step(
            self._session,
            run_id=self._run_id,
            conversation_id=self._conversation_id,
            user_id=self._user_id,
            assistant=self._assistant,
            node=node_name,
            input_summary=input_summary,
            duration_ms=self._elapsed_ms(started_at),
            status="ERROR",
            error_message=str(error),
        )

    # --- Tool callbacks ---

    def on_tool_start(
        self,
        serialized: dict[str, Any] | None,
        input_str: str,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        inputs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        tool_name = serialized.get("name") if isinstance(serialized, dict) else "unknown_tool"
        node_name = "tool"
        if isinstance(metadata, dict) and isinstance(metadata.get("langgraph_node"), str):
            node_name = metadata["langgraph_node"]
        self._active[run_id] = (
            time.perf_counter(),
            node_name,
            str(tool_name),
            summarize_payload(inputs if inputs is not None else input_str),
        )

    def on_tool_end(
        self,
        output: Any,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        state = self._active.pop(run_id, None)
        started_at, node_name, tool_name, input_summary = (
            state if state is not None else (time.perf_counter(), "tool", "unknown_tool", {})
        )
        record_run_step(
            self._session,
            run_id=self._run_id,
            conversation_id=self._conversation_id,
            user_id=self._user_id,
            assistant=self._assistant,
            node=node_name,
            tool_name=tool_name,
            input_summary=input_summary,
            output_summary=summarize_payload(output),
            duration_ms=self._elapsed_ms(started_at),
            status="OK",
        )

    def on_tool_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        state = self._active.pop(run_id, None)
        started_at, node_name, tool_name, input_summary = (
            state if state is not None else (time.perf_counter(), "tool", "unknown_tool", {})
        )
        record_run_step(
            self._session,
            run_id=self._run_id,
            conversation_id=self._conversation_id,
            user_id=self._user_id,
            assistant=self._assistant,
            node=node_name,
            tool_name=tool_name,
            input_summary=input_summary,
            duration_ms=self._elapsed_ms(started_at),
            status="ERROR",
            error_message=str(error),
        )
