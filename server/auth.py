from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import secrets
import threading

from fastapi import Depends, HTTPException, Request, Response, status
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from server.db import SESSIONS_COLLECTION, USERS_COLLECTION, get_database
from server.schemas import RegisterRequest, UserPublic, UserRecord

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
        created_at=user.created_at,
    )


def _deserialize_user(doc: dict[str, object]) -> UserRecord:
    cleaned = {key: value for key, value in doc.items() if key != "_id"}
    return UserRecord.model_validate(cleaned)


def _parse_expiry(raw_expiry: object) -> datetime | None:
    if isinstance(raw_expiry, datetime):
        return (
            raw_expiry.replace(tzinfo=timezone.utc)
            if raw_expiry.tzinfo is None
            else raw_expiry.astimezone(timezone.utc)
        )
    if isinstance(raw_expiry, str):
        try:
            parsed = datetime.fromisoformat(raw_expiry)
        except ValueError:
            return None
        return (
            parsed.replace(tzinfo=timezone.utc)
            if parsed.tzinfo is None
            else parsed.astimezone(timezone.utc)
        )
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
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=get_session_ttl_hours())
    db[SESSIONS_COLLECTION].insert_one(
        {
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
    if expires_at is None or expires_at <= datetime.now(timezone.utc):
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
    result = db[SESSIONS_COLLECTION].delete_one(
        {"token_hash": hash_session_token(stripped)}
    )
    return bool(getattr(result, "deleted_count", 0) > 0)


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
