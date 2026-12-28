import hashlib
import hmac
import os
import secrets
import threading
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import Depends, HTTPException, Request, Response, status
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError
from backend.models import (
    ANALYSES_COLLECTION,
    ANALYSIS_EVENT_COUNTERS_COLLECTION,
    ANALYSIS_EVENTS_COLLECTION,
    ANALYSIS_JOBS_COLLECTION,
    AUTH_TOKENS_COLLECTION,
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENTS_COLLECTION,
    REPORT_FEEDBACK_COLLECTION,
    SESSIONS_COLLECTION,
    SHARE_LINKS_COLLECTION,
    TRACES_COLLECTION,
    USERS_COLLECTION,
    get_database,
)
from backend.models.schemas import RegisterRequest, UserPublic, UserRecord

PBKDF2_ITERATIONS = 600_000
DEFAULT_SESSION_TTL_HOURS = 168
SESSION_COOKIE_NAME = "terravyn_session"

_dummy_hash_lock = threading.Lock()
_dummy_password_hash: str | None = None


def _get_dummy_password_hash() -> str:
    """Lazily compute a cached PBKDF2 hash used to equalize missing-user login timing."""
    global _dummy_password_hash
    with _dummy_hash_lock:
        if _dummy_password_hash is None:
            _dummy_password_hash = hash_password(secrets.token_urlsafe(32))
        return _dummy_password_hash


def get_session_ttl_hours() -> int:
    """Return configured session lifetime in hours, defaulting to 7 days."""
    raw = os.getenv("SESSION_TTL_HOURS", str(DEFAULT_SESSION_TTL_HOURS)).strip()
    try:
        parsed = int(raw)
    except ValueError:
        return DEFAULT_SESSION_TTL_HOURS
    return max(1, parsed)


def hash_password(password: str) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2 hash string."""
    try:
        scheme, iter_str, salt_hex, expected_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(expected_hex)
    except ValueError:
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual, expected)


def hash_session_token(token: str) -> str:
    """Hash an opaque session token before persisting or looking it up."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _to_public_user(user: UserRecord) -> UserPublic:
    return UserPublic(
        id=user.id,
        name=user.name,
        email=user.email,
        email_verified=user.email_verified,
        email_verified_at=user.email_verified_at,
        created_at=user.created_at,
    )


def _deserialize_user(doc: dict[str, object]) -> UserRecord:
    cleaned = {
        key: value for key, value in doc.items() if key not in {"_id", "notification_prefs"}
    }
    return UserRecord.model_validate(cleaned)


def _parse_expiry(raw_expiry: object) -> datetime | None:
    if isinstance(raw_expiry, datetime):
        return (
            raw_expiry.replace(tzinfo=UTC)
            if raw_expiry.tzinfo is None
            else raw_expiry.astimezone(UTC)
        )
    if isinstance(raw_expiry, str):
        try:
            parsed = datetime.fromisoformat(raw_expiry)
        except ValueError:
            return None
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    return None


def create_user_account(db: Database, payload: RegisterRequest) -> UserPublic:
    """Create a new user account, rejecting duplicate normalized email addresses."""
    normalized_email = payload.email.strip().lower()
    if db[USERS_COLLECTION].find_one({"email": normalized_email}) is not None:
        raise ValueError("An account with this email already exists.")

    record = UserRecord(
        name=payload.name,
        email=normalized_email,
        password_hash=hash_password(payload.password),
    )
    doc = record.model_dump(mode="json")
    try:
        db[USERS_COLLECTION].insert_one(doc)
    except DuplicateKeyError as exc:
        raise ValueError("An account with this email already exists.") from exc
    return _to_public_user(record)


def authenticate_user(db: Database, email: str, password: str) -> UserPublic | None:
    """Validate user credentials and return the public user record on success."""
    normalized_email = email.strip().lower()
    doc = db[USERS_COLLECTION].find_one({"email": normalized_email})
    if doc is None:
        # Equalize response timing with the existing-user verification path.
        verify_password(password, _get_dummy_password_hash())
        return None
    record = _deserialize_user(doc)
    if not verify_password(password, record.password_hash):
        return None
    return _to_public_user(record)


def create_session(db: Database, user_id: str) -> str:
    """Create and persist a new opaque bearer session token for a user."""
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    expires_at = now + timedelta(hours=get_session_ttl_hours())
    db[SESSIONS_COLLECTION].insert_one(
        {
            "session_id": str(uuid4()),
            "token_hash": hash_session_token(raw_token),
            "user_id": user_id,
            "created_at": now,
            "expires_at": expires_at,
        }
    )
    return raw_token


def get_user_for_token(db: Database, raw_token: str) -> UserPublic | None:
    """Resolve an active session token to its owning user, deleting expired sessions."""
    stripped = raw_token.strip()
    if not stripped:
        return None

    token_hash = hash_session_token(stripped)
    session_doc = db[SESSIONS_COLLECTION].find_one({"token_hash": token_hash})
    if session_doc is None:
        return None

    expires_at = _parse_expiry(session_doc.get("expires_at"))
    if expires_at is None or expires_at <= datetime.now(UTC):
        db[SESSIONS_COLLECTION].delete_one({"token_hash": token_hash})
        return None

    user_doc = db[USERS_COLLECTION].find_one({"id": session_doc.get("user_id")})
    if user_doc is None:
        return None
    return _to_public_user(_deserialize_user(user_doc))


def revoke_session(db: Database, raw_token: str) -> bool:
    """Delete a stored session by its raw bearer token."""
    stripped = raw_token.strip()
    if not stripped:
        return False
    result = db[SESSIONS_COLLECTION].delete_one({"token_hash": hash_session_token(stripped)})
    return bool(getattr(result, "deleted_count", 0) > 0)


def revoke_all_user_sessions(db: Database, user_id: str) -> int:
    """Revoke every active session owned by a user."""
    result = db[SESSIONS_COLLECTION].delete_many({"user_id": user_id})
    return int(getattr(result, "deleted_count", 0) or 0)


def update_user_name(db: Database, user_id: str, new_name: str) -> UserPublic | None:
    """Update a user's display name and return the updated public profile."""
    cleaned = new_name.strip()
    if len(cleaned) < 2:
        raise ValueError("Name must be at least 2 characters long.")
    db[USERS_COLLECTION].update_one({"id": user_id}, {"$set": {"name": cleaned}})
    doc = db[USERS_COLLECTION].find_one({"id": user_id})
    if doc is None:
        return None
    return _to_public_user(_deserialize_user(doc))


def change_user_password(
    db: Database,
    *,
    user_id: str,
    current_password: str,
    new_password: str,
    keep_token_hash: str | None = None,
) -> bool:
    """Verify current password, update hash, and revoke all other active sessions."""
    user_doc = db[USERS_COLLECTION].find_one({"id": user_id})
    if user_doc is None:
        return False
    record = _deserialize_user(user_doc)
    if not verify_password(current_password, record.password_hash):
        return False
    db[USERS_COLLECTION].update_one(
        {"id": user_id},
        {"$set": {"password_hash": hash_password(new_password)}},
    )
    if keep_token_hash:
        revoke_other_user_sessions(db, user_id=user_id, keep_token_hash=keep_token_hash)
    else:
        revoke_all_user_sessions(db, user_id)
    return True


def list_user_sessions(
    db: Database,
    *,
    user_id: str,
    current_token_hash: str,
) -> list[dict[str, object]]:
    """List active (non-expired) sessions without exposing raw tokens or full hashes."""
    now = datetime.now(UTC)
    items: list[dict[str, object]] = []
    for doc in db[SESSIONS_COLLECTION].find({"user_id": user_id}):
        expires_at = _parse_expiry(doc.get("expires_at"))
        created_at = _parse_expiry(doc.get("created_at"))
        if expires_at is None or expires_at <= now or created_at is None:
            continue
        token_hash = str(doc.get("token_hash", ""))
        sid = str(doc.get("session_id") or token_hash[:16])
        items.append(
            {
                "id": sid,
                "created_at": created_at,
                "expires_at": expires_at,
                "is_current": hmac.compare_digest(token_hash, current_token_hash),
            }
        )
    items.sort(
        key=lambda item: (bool(item["is_current"]), str(item["created_at"])),
        reverse=True,
    )
    return items


def revoke_user_session_by_id(
    db: Database,
    *,
    user_id: str,
    session_id: str,
) -> bool:
    """Revoke a specific session owned by the user using its opaque session_id."""
    for doc in db[SESSIONS_COLLECTION].find({"user_id": user_id}):
        token_hash = str(doc.get("token_hash", ""))
        sid = str(doc.get("session_id") or token_hash[:16])
        if hmac.compare_digest(sid, session_id):
            res = db[SESSIONS_COLLECTION].delete_one({"token_hash": token_hash})
            return bool(getattr(res, "deleted_count", 0) > 0)
    return False


def revoke_other_user_sessions(
    db: Database,
    *,
    user_id: str,
    keep_token_hash: str,
) -> int:
    """Revoke all active sessions for the user except the current one."""
    removed = 0
    for doc in list(db[SESSIONS_COLLECTION].find({"user_id": user_id})):
        token_hash = str(doc.get("token_hash", ""))
        if not hmac.compare_digest(token_hash, keep_token_hash):
            res = db[SESSIONS_COLLECTION].delete_one({"token_hash": token_hash})
            removed += int(getattr(res, "deleted_count", 0) or 0)
    return removed


def create_action_token(
    db: Database,
    *,
    user_id: str,
    purpose: str,
    ttl_hours: int = 24,
) -> str:
    """Create a single-use hashed token for email verification or password reset."""
    db[AUTH_TOKENS_COLLECTION].delete_many({"user_id": user_id, "purpose": purpose})
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    db[AUTH_TOKENS_COLLECTION].insert_one(
        {
            "token_hash": hash_session_token(raw_token),
            "user_id": user_id,
            "purpose": purpose,
            "created_at": now,
            "expires_at": now + timedelta(hours=max(1, ttl_hours)),
        }
    )
    return raw_token


def consume_action_token(
    db: Database,
    *,
    raw_token: str,
    purpose: str,
) -> str | None:
    """Atomically consume a valid single-use action token and return its user_id."""
    stripped = raw_token.strip()
    if not stripped:
        return None
    doc = db[AUTH_TOKENS_COLLECTION].find_one_and_delete(
        {
            "token_hash": hash_session_token(stripped),
            "purpose": purpose,
        }
    )
    if doc is None:
        return None
    expires_at = _parse_expiry(doc.get("expires_at"))
    if expires_at is None or expires_at <= datetime.now(UTC):
        return None
    user_id = doc.get("user_id")
    return str(user_id) if user_id else None


def find_user_by_email(db: Database, email: str) -> UserPublic | None:
    """Look up a public user record by normalized email address."""
    doc = db[USERS_COLLECTION].find_one({"email": email.strip().lower()})
    if doc is None:
        return None
    return _to_public_user(_deserialize_user(doc))


def verify_user_email(db: Database, raw_token: str) -> UserPublic | None:
    """Consume an email verification token and mark the account as verified."""
    user_id = consume_action_token(db, raw_token=raw_token, purpose="email_verification")
    if user_id is None:
        return None
    now = datetime.now(UTC)
    db[USERS_COLLECTION].update_one(
        {"id": user_id},
        {"$set": {"email_verified": True, "email_verified_at": now}},
    )
    updated = db[USERS_COLLECTION].find_one({"id": user_id})
    if updated is None:
        return None
    return _to_public_user(_deserialize_user(updated))


def reset_user_password(db: Database, raw_token: str, new_password: str) -> bool:
    """Consume a password reset token, update hash, and revoke all user sessions."""
    user_id = consume_action_token(db, raw_token=raw_token, purpose="password_reset")
    if user_id is None:
        return False
    user_doc = db[USERS_COLLECTION].find_one({"id": user_id})
    if user_doc is None:
        return False
    db[USERS_COLLECTION].update_one(
        {"id": user_id},
        {"$set": {"password_hash": hash_password(new_password)}},
    )
    revoke_all_user_sessions(db, user_id)
    return True


def export_user_data(db: Database, user_id: str) -> dict[str, object]:
    """Export all personal and research data owned by a user (GDPR portability)."""
    user_doc = db[USERS_COLLECTION].find_one({"id": user_id})
    if user_doc is None:
        raise LookupError("User account not found.")
    public_user = _to_public_user(_deserialize_user(user_doc))

    analyses = [
        {key: val for key, val in doc.items() if key != "_id"}
        for doc in db[ANALYSES_COLLECTION].find({"owner_id": user_id})
    ]
    analysis_ids = [str(doc["id"]) for doc in analyses if doc.get("id")]
    traces = (
        [
            {key: val for key, val in doc.items() if key != "_id"}
            for doc in db[TRACES_COLLECTION].find({"analysis_id": {"$in": analysis_ids}})
        ]
        if analysis_ids
        else []
    )
    return {
        "exported_at": datetime.now(UTC).isoformat(),
        "user": public_user.model_dump(mode="json"),
        "analyses": analyses,
        "traces": traces,
    }


def delete_user_account(db: Database, user_id: str, password: str) -> bool:
    """Verify password and cascade-delete all data belonging to a user (GDPR erasure)."""
    user_doc = db[USERS_COLLECTION].find_one({"id": user_id})
    if user_doc is None:
        return False
    record = _deserialize_user(user_doc)
    if not verify_password(password, record.password_hash):
        return False

    analysis_ids = [
        str(doc["id"])
        for doc in db[ANALYSES_COLLECTION].find({"owner_id": user_id})
        if doc.get("id")
    ]
    if analysis_ids:
        db[TRACES_COLLECTION].delete_many({"analysis_id": {"$in": analysis_ids}})
        db[ANALYSIS_JOBS_COLLECTION].delete_many({"analysis_id": {"$in": analysis_ids}})
        db[ANALYSIS_EVENTS_COLLECTION].delete_many({"analysis_id": {"$in": analysis_ids}})
        db[ANALYSIS_EVENT_COUNTERS_COLLECTION].delete_many({"analysis_id": {"$in": analysis_ids}})
    db[ANALYSES_COLLECTION].delete_many({"owner_id": user_id})
    db[SESSIONS_COLLECTION].delete_many({"user_id": user_id})
    db[AUTH_TOKENS_COLLECTION].delete_many({"user_id": user_id})
    db[SHARE_LINKS_COLLECTION].delete_many({"owner_id": user_id})
    db[DOCUMENT_CHUNKS_COLLECTION].delete_many({"owner_id": user_id})
    db[DOCUMENTS_COLLECTION].delete_many({"owner_id": user_id})
    db[REPORT_FEEDBACK_COLLECTION].delete_many({"owner_id": user_id})
    db[USERS_COLLECTION].delete_one({"id": user_id})
    return True


def should_use_secure_cookie(request: Request) -> bool:
    """Return True when session cookies should carry the Secure attribute."""
    raw = os.getenv("COOKIE_SECURE", "").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False

    forwarded_proto = request.headers.get("x-forwarded-proto", "").strip()
    if forwarded_proto:
        first_proto = forwarded_proto.split(",")[0].strip().lower()
        return first_proto == "https"
    return request.url.scheme.lower() == "https"


def set_session_cookie(
    response: Response,
    request: Request,
    raw_token: str,
) -> None:
    """Attach the session token as an HttpOnly SameSite=Lax cookie."""
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=get_session_ttl_hours() * 3600,
        path="/",
        httponly=True,
        samesite="lax",
        secure=should_use_secure_cookie(request),
    )


def clear_session_cookie(response: Response, request: Request) -> None:
    """Clear the HttpOnly session cookie from the client."""
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=should_use_secure_cookie(request),
    )


def extract_auth_token(request: Request) -> str:
    """Extract a session token from Authorization header or HttpOnly cookie."""
    auth_header = request.headers.get("authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
    if cookie_token:
        return cookie_token
    return ""


def get_current_user(
    request: Request,
    db: Database = Depends(get_database),
) -> UserPublic:
    """Require a valid user session and return the authenticated user."""
    raw_token = extract_auth_token(request)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = get_user_for_token(db, raw_token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user
