from collections import deque
from collections.abc import Callable
import math
import os
import threading
import time

from fastapi import Depends, HTTPException, Request, status

from server.auth import get_current_user
from server.schemas import UserPublic

DEFAULT_WINDOW_SECONDS = 3600
DEFAULT_CREATE_USER_LIMIT = 10
DEFAULT_CREATE_IP_LIMIT = 20
DEFAULT_WHATIF_USER_LIMIT = 20
DEFAULT_WHATIF_IP_LIMIT = 40


def _parse_positive_int(env_name: str, default: int) -> int:
    raw = os.getenv(env_name, str(default)).strip()
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return max(1, parsed)


def get_client_ip(request: Request) -> str:
    """Resolve client IP from reverse-proxy headers or socket peer address."""
    forwarded_for = request.headers.get("x-forwarded-for", "").strip()
    if forwarded_for:
        first_hop = forwarded_for.split(",")[0].strip()
        if first_hop:
            return first_hop
    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by user and IP."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self._lock = threading.Lock()
        self._clock = clock or time.monotonic
        self._buckets: dict[str, deque[float]] = {}

    def _prune(self, key: str, now: float, window_seconds: int) -> deque[float]:
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = deque()
            self._buckets[key] = bucket
        cutoff = now - window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        return bucket

    def check_and_consume(
        self,
        checks: list[tuple[str, int]],
        window_seconds: int,
    ) -> tuple[bool, int | None]:
        """Atomically verify all limit buckets and record one hit if every check passes."""
        with self._lock:
            now = self._clock()
            pruned: list[deque[float]] = []
            for key, limit in checks:
                bucket = self._prune(key, now, window_seconds)
                if len(bucket) >= limit:
                    retry_after = max(1, math.ceil(bucket[0] + window_seconds - now))
                    return False, retry_after
                pruned.append(bucket)

            for bucket in pruned:
                bucket.append(now)
            return True, None


def get_rate_limiter(request: Request) -> SlidingWindowRateLimiter:
    """Resolve or lazily initialize the shared rate limiter on app state."""
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        limiter = SlidingWindowRateLimiter()
        request.app.state.rate_limiter = limiter
    return limiter


def _enforce_rate_limit(
    *,
    scope: str,
    label: str,
    request: Request,
    current_user: UserPublic,
    limiter: SlidingWindowRateLimiter,
    user_env: str,
    default_user_limit: int,
    ip_env: str,
    default_ip_limit: int,
) -> None:
    window_seconds = _parse_positive_int(
        "RATE_LIMIT_WINDOW_SECONDS",
        DEFAULT_WINDOW_SECONDS,
    )
    user_limit = _parse_positive_int(user_env, default_user_limit)
    ip_limit = _parse_positive_int(ip_env, default_ip_limit)
    client_ip = get_client_ip(request)

    allowed, retry_after = limiter.check_and_consume(
        checks=[
            (f"user:{scope}:{current_user.id}", user_limit),
            (f"ip:{scope}:{client_ip}", ip_limit),
        ],
        window_seconds=window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Rate limit exceeded for {label}. "
                f"Please wait {retry_after} seconds and try again."
            ),
            headers={"Retry-After": str(retry_after)},
        )


def enforce_create_rate_limit(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
) -> None:
    """Enforce per-user and per-IP limits on POST /api/analyses."""
    _enforce_rate_limit(
        scope="create_analysis",
        label="creating new analyses",
        request=request,
        current_user=current_user,
        limiter=limiter,
        user_env="RATE_LIMIT_CREATE_USER",
        default_user_limit=DEFAULT_CREATE_USER_LIMIT,
        ip_env="RATE_LIMIT_CREATE_IP",
        default_ip_limit=DEFAULT_CREATE_IP_LIMIT,
    )


def enforce_what_if_rate_limit(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
) -> None:
    """Enforce per-user and per-IP limits on POST /api/analyses/{id}/what-if."""
    _enforce_rate_limit(
        scope="what_if_pricing",
        label="what-if pricing simulations",
        request=request,
        current_user=current_user,
        limiter=limiter,
        user_env="RATE_LIMIT_WHATIF_USER",
        default_user_limit=DEFAULT_WHATIF_USER_LIMIT,
        ip_env="RATE_LIMIT_WHATIF_IP",
        default_ip_limit=DEFAULT_WHATIF_IP_LIMIT,
    )
