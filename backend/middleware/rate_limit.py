import hashlib
import math
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from fastapi import Depends, HTTPException, Request, status
from pymongo import ReturnDocument
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError
from backend.middleware.auth import get_current_user
from backend.models import RATE_LIMITS_COLLECTION
from backend.models.schemas import UserPublic

DEFAULT_WINDOW_SECONDS = 3600
DEFAULT_CREATE_USER_LIMIT = 10
DEFAULT_CREATE_IP_LIMIT = 20
DEFAULT_WHATIF_USER_LIMIT = 20
DEFAULT_WHATIF_IP_LIMIT = 40
DEFAULT_AUTH_WINDOW_SECONDS = 900
DEFAULT_LOGIN_IP_LIMIT = 20
DEFAULT_LOGIN_EMAIL_LIMIT = 10
DEFAULT_REGISTER_IP_LIMIT = 10
DEFAULT_REGISTER_EMAIL_LIMIT = 5


def _parse_positive_int(env_name: str, default: int) -> int:
    raw = os.getenv(env_name, str(default)).strip()
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return max(1, parsed)


def _trust_proxy_headers() -> bool:
    """Return True only when explicitly deployed behind a trusted reverse proxy."""
    raw = os.getenv("TRUST_PROXY_HEADERS", "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def get_client_ip(request: Request) -> str:
    """Resolve client IP from socket peer address, or proxy headers if trusted."""
    if _trust_proxy_headers():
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


class RateLimiter(Protocol):
    def check_and_consume(
        self,
        checks: list[tuple[str, int]],
        window_seconds: int,
    ) -> tuple[bool, int | None]: ...


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter with expired-bucket eviction."""

    def __init__(
        self,
        clock: Callable[[], float] | None = None,
        evict_every: int = 256,
    ) -> None:
        self._lock = threading.Lock()
        self._clock = clock or time.monotonic
        self._evict_every = max(1, evict_every)
        self._ops_since_eviction = 0
        self._buckets: dict[str, deque[float]] = {}
        self._bucket_windows: dict[str, int] = {}

    def _prune(
        self,
        key: str,
        now: float,
        window_seconds: int,
    ) -> deque[float] | None:
        bucket = self._buckets.get(key)
        if bucket is None:
            return None
        cutoff = now - window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if not bucket:
            self._buckets.pop(key, None)
            self._bucket_windows.pop(key, None)
            return None
        return bucket

    def evict_expired(self, now: float | None = None) -> int:
        """Remove all buckets whose timestamps have fallen outside their window."""
        with self._lock:
            return self._evict_expired_locked(self._clock() if now is None else now)

    def _evict_expired_locked(self, now: float) -> int:
        evicted = 0
        for key in list(self._buckets.keys()):
            window_seconds = self._bucket_windows.get(key, DEFAULT_WINDOW_SECONDS)
            if self._prune(key, now, window_seconds) is None:
                evicted += 1
        self._ops_since_eviction = 0
        return evicted

    def check_and_consume(
        self,
        checks: list[tuple[str, int]],
        window_seconds: int,
    ) -> tuple[bool, int | None]:
        """Atomically verify all limit buckets and record one hit if every check passes."""
        with self._lock:
            now = self._clock()
            self._ops_since_eviction += 1
            if self._ops_since_eviction >= self._evict_every:
                self._evict_expired_locked(now)

            for key, limit in checks:
                bucket = self._prune(key, now, window_seconds)
                if bucket is not None and len(bucket) >= limit:
                    retry_after = max(1, math.ceil(bucket[0] + window_seconds - now))
                    return False, retry_after

            for key, _limit in checks:
                bucket = self._buckets.get(key)
                if bucket is None:
                    bucket = deque()
                    self._buckets[key] = bucket
                self._bucket_windows[key] = window_seconds
                bucket.append(now)
            return True, None

    def get_count(self, key: str, window_seconds: int) -> int:
        """Return current active hit count in window without consuming quota."""
        with self._lock:
            bucket = self._prune(key, self._clock(), window_seconds)
            return len(bucket) if bucket is not None else 0


class MongoSlidingWindowRateLimiter:
    """Multi-replica MongoDB-backed weighted sliding-window rate limiter with TTL."""

    def __init__(
        self,
        db: Database,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._collection = db[RATE_LIMITS_COLLECTION]
        self._clock = clock or time.time

    def _increment_bucket(
        self,
        bucket_key: str,
        window_seconds: int,
        expires_at: datetime,
    ) -> int:
        for attempt in range(2):
            try:
                doc = self._collection.find_one_and_update(
                    {"bucket_key": bucket_key},
                    {
                        "$inc": {"count": 1},
                        "$set": {
                            "window_seconds": window_seconds,
                            "expires_at": expires_at,
                        },
                    },
                    upsert=True,
                    return_document=ReturnDocument.AFTER,
                )
                return int((doc or {}).get("count", 1))
            except DuplicateKeyError:
                if attempt == 1:
                    raise
        return 1

    def _decrement_bucket(self, bucket_key: str) -> None:
        self._collection.update_one(
            {"bucket_key": bucket_key},
            {"$inc": {"count": -1}},
        )

    def check_and_consume(
        self,
        checks: list[tuple[str, int]],
        window_seconds: int,
    ) -> tuple[bool, int | None]:
        """Atomically enforce shared per-key limits using MongoDB sliding-window counters."""
        now = self._clock()
        window_slot = int(now // window_seconds)
        elapsed_in_window = now - (window_slot * window_seconds)
        prev_weight = max(0.0, 1.0 - (elapsed_in_window / window_seconds))
        retry_after = max(1, math.ceil(window_seconds - elapsed_in_window))
        expires_at = datetime.fromtimestamp(
            (window_slot + 2) * window_seconds,
            tz=UTC,
        )

        # Preflight check across all buckets before incrementing any counter.
        prev_counts: dict[str, int] = {}
        for key, limit in checks:
            prev_doc = self._collection.find_one({"bucket_key": f"{key}:{window_slot - 1}"})
            curr_doc = self._collection.find_one({"bucket_key": f"{key}:{window_slot}"})
            prev_count = max(0, int((prev_doc or {}).get("count", 0)))
            curr_count = max(0, int((curr_doc or {}).get("count", 0)))
            prev_counts[key] = prev_count
            if (prev_count * prev_weight) + curr_count >= limit:
                return False, retry_after

        incremented_keys: list[tuple[str, str, int]] = []
        exceeded = False
        for key, limit in checks:
            bucket_key = f"{key}:{window_slot}"
            new_count = self._increment_bucket(bucket_key, window_seconds, expires_at)
            incremented_keys.append((key, bucket_key, new_count))
            if (prev_counts[key] * prev_weight) + new_count > limit:
                exceeded = True

        if exceeded:
            for _key, bucket_key, _count in incremented_keys:
                self._decrement_bucket(bucket_key)
            return False, retry_after

        return True, None

    def get_count(self, key: str, window_seconds: int) -> int:
        """Return weighted sliding-window count without incrementing any bucket."""
        now = self._clock()
        window_slot = int(now // window_seconds)
        elapsed_in_window = now - (window_slot * window_seconds)
        prev_weight = max(0.0, 1.0 - (elapsed_in_window / window_seconds))
        prev_doc = self._collection.find_one({"bucket_key": f"{key}:{window_slot - 1}"})
        curr_doc = self._collection.find_one({"bucket_key": f"{key}:{window_slot}"})
        prev_count = max(0, int((prev_doc or {}).get("count", 0)))
        curr_count = max(0, int((curr_doc or {}).get("count", 0)))
        return min(
            max(0, math.floor((prev_count * prev_weight) + curr_count + 1e-9)),
            prev_count + curr_count,
        )


def get_rate_limiter(request: Request) -> RateLimiter:
    """Resolve the shared rate limiter from app state (MongoDB-backed when DB is set)."""
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        db = getattr(request.app.state, "database", None)
        limiter = (
            MongoSlidingWindowRateLimiter(db) if db is not None else SlidingWindowRateLimiter()
        )
        request.app.state.rate_limiter = limiter
    return limiter


def _enforce_rate_limit(
    *,
    scope: str,
    label: str,
    request: Request,
    current_user: UserPublic,
    limiter: RateLimiter,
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
                f"Rate limit exceeded for {label}. Please wait {retry_after} seconds and try again."
            ),
            headers={"Retry-After": str(retry_after)},
        )


def enforce_create_rate_limit(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
    limiter: RateLimiter = Depends(get_rate_limiter),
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


def _hash_rate_limit_identifier(value: str) -> str:
    """Hash normalized emails so raw addresses are not stored in limiter keys."""
    return hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()[:32]


def _enforce_auth_rate_limit(
    *,
    scope: str,
    label: str,
    request: Request,
    email: str,
    limiter: RateLimiter,
    ip_env: str,
    default_ip_limit: int,
    email_env: str,
    default_email_limit: int,
) -> None:
    window_seconds = _parse_positive_int(
        "RATE_LIMIT_AUTH_WINDOW_SECONDS",
        DEFAULT_AUTH_WINDOW_SECONDS,
    )
    ip_limit = _parse_positive_int(ip_env, default_ip_limit)
    email_limit = _parse_positive_int(email_env, default_email_limit)
    client_ip = get_client_ip(request)
    email_key = _hash_rate_limit_identifier(email)

    allowed, retry_after = limiter.check_and_consume(
        checks=[
            (f"ip:{scope}:{client_ip}", ip_limit),
            (f"email:{scope}:{email_key}", email_limit),
        ],
        window_seconds=window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(f"Too many {label} attempts. Please wait {retry_after} seconds and try again."),
            headers={"Retry-After": str(retry_after)},
        )


def enforce_login_rate_limit(
    request: Request,
    email: str,
    limiter: RateLimiter,
) -> None:
    """Enforce per-IP and per-email limits on POST /api/auth/login."""
    _enforce_auth_rate_limit(
        scope="auth_login",
        label="login",
        request=request,
        email=email,
        limiter=limiter,
        ip_env="RATE_LIMIT_LOGIN_IP",
        default_ip_limit=DEFAULT_LOGIN_IP_LIMIT,
        email_env="RATE_LIMIT_LOGIN_EMAIL",
        default_email_limit=DEFAULT_LOGIN_EMAIL_LIMIT,
    )


def enforce_register_rate_limit(
    request: Request,
    email: str,
    limiter: RateLimiter,
) -> None:
    """Enforce per-IP and per-email limits on POST /api/auth/register."""
    _enforce_auth_rate_limit(
        scope="auth_register",
        label="registration",
        request=request,
        email=email,
        limiter=limiter,
        ip_env="RATE_LIMIT_REGISTER_IP",
        default_ip_limit=DEFAULT_REGISTER_IP_LIMIT,
        email_env="RATE_LIMIT_REGISTER_EMAIL",
        default_email_limit=DEFAULT_REGISTER_EMAIL_LIMIT,
    )


def enforce_password_reset_rate_limit(
    request: Request,
    email: str,
    limiter: RateLimiter,
) -> None:
    """Enforce per-IP and per-email limits on password reset requests."""
    _enforce_auth_rate_limit(
        scope="auth_password_reset",
        label="password reset",
        request=request,
        email=email,
        limiter=limiter,
        ip_env="RATE_LIMIT_RESET_IP",
        default_ip_limit=10,
        email_env="RATE_LIMIT_RESET_EMAIL",
        default_email_limit=5,
    )


def enforce_email_verify_rate_limit(
    request: Request,
    user_id: str,
    limiter: RateLimiter,
) -> None:
    """Enforce per-IP and per-user limits on email verification requests."""
    _enforce_auth_rate_limit(
        scope="auth_email_verify",
        label="email verification",
        request=request,
        email=user_id,
        limiter=limiter,
        ip_env="RATE_LIMIT_VERIFY_IP",
        default_ip_limit=10,
        email_env="RATE_LIMIT_VERIFY_USER",
        default_email_limit=5,
    )


def enforce_what_if_rate_limit(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
    limiter: RateLimiter = Depends(get_rate_limiter),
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


def get_user_quota_status(user_id: str, limiter: RateLimiter) -> dict[str, object]:
    """Return current per-user usage vs configured rate-limit quotas."""
    window_seconds = _parse_positive_int(
        "RATE_LIMIT_WINDOW_SECONDS",
        DEFAULT_WINDOW_SECONDS,
    )
    create_limit = _parse_positive_int("RATE_LIMIT_CREATE_USER", DEFAULT_CREATE_USER_LIMIT)
    whatif_limit = _parse_positive_int("RATE_LIMIT_WHATIF_USER", DEFAULT_WHATIF_USER_LIMIT)

    def _read_count(key: str) -> int:
        getter = getattr(limiter, "get_count", None)
        if callable(getter):
            return int(getter(key, window_seconds))
        return 0

    create_used = _read_count(f"user:create_analysis:{user_id}")
    whatif_used = _read_count(f"user:what_if_pricing:{user_id}")
    return {
        "window_seconds": window_seconds,
        "buckets": [
            {
                "scope": "create_analysis",
                "used": create_used,
                "limit": create_limit,
                "remaining": max(0, create_limit - create_used),
                "window_seconds": window_seconds,
            },
            {
                "scope": "what_if_pricing",
                "used": whatif_used,
                "limit": whatif_limit,
                "remaining": max(0, whatif_limit - whatif_used),
                "window_seconds": window_seconds,
            },
        ],
    }
