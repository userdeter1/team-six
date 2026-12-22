"""Factory du checkpointer LangGraph (indispensable pour `interrupt()` et `Command(resume=...)`).

Isole `MemorySaver` derrière `get_checkpointer()` afin de permettre un basculement
transparent vers `PostgresSaver` sans modifier aucun graphe A0-A9.
"""

from __future__ import annotations

from threading import Lock
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver

_LOCK = Lock()
_CHECKPOINTER: BaseCheckpointSaver[Any] | None = None


def get_checkpointer() -> BaseCheckpointSaver[Any]:
    """Retourne l'instance de checkpointer LangGraph active (MemorySaver par défaut)."""
    global _CHECKPOINTER
    if _CHECKPOINTER is None:
        with _LOCK:
            if _CHECKPOINTER is None:
                _CHECKPOINTER = MemorySaver()
    return _CHECKPOINTER


def reset_checkpointer() -> None:
    """Réinitialise le checkpointer en mémoire (utilisé principalement par la suite de tests)."""
    global _CHECKPOINTER
    with _LOCK:
        _CHECKPOINTER = None
