"""Limitation de débit (rate limiting) par fenêtre glissante pour les endpoints sensibles."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from recrutement_api.core.config import Settings, get_settings


class _SlidingWindowLimiter:
    """Compteur thread-safe en mémoire par clé `(scope, client_ip)`."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(self, scope: str, key: str, *, max_requests: int, window_seconds: int) -> int | None:
        """Retourne `None` si autorisé, ou le délai `Retry-After` (secondes) si bloqué."""
        now = time.monotonic()
        cutoff = now - float(window_seconds)
        bucket_key = (scope, key)
        with self._lock:
            bucket = self._buckets[bucket_key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                return max(1, int(window_seconds - (now - bucket[0])) + 1)
            bucket.append(now)
            return None

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


_LIMITER = _SlidingWindowLimiter()


def reset_rate_limits() -> None:
    """Réinitialise tous les compteurs (utile en test)."""
    _LIMITER.reset()


def _extract_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").strip()
    if forwarded:
        first_hop = forwarded.split(",", 1)[0].strip()
        if first_hop:
            return first_hop
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def rate_limit(
    scope: str,
    *,
    max_requests: int,
    window_seconds: int = 60,
) -> Callable[..., None]:
    """Fabrique une dépendance FastAPI limitant le nombre de requêtes par IP."""

    def _dependency(
        request: Request,
        settings: Annotated[Settings, Depends(get_settings)],
    ) -> None:
        if settings.app_env == "test" or not settings.rate_limit_enabled:
            return
        client_ip = _extract_client_ip(request)
        retry_after = _LIMITER.check(
            scope,
            client_ip,
            max_requests=max_requests,
            window_seconds=window_seconds,
        )
        if retry_after is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "error": "Trop de requêtes. Veuillez patienter avant de réessayer.",
                    "code": "RATE_LIMIT_EXCEEDED",
                },
                headers={"Retry-After": str(retry_after)},
            )

    return _dependency
