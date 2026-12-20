from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pymongo.database import Database

from server.auth import (
    authenticate_user,
    clear_session_cookie,
    create_session,
    create_user_account,
    extract_auth_token,
    get_current_user,
    revoke_session,
    set_session_cookie,
)
from server.rate_limit import (
    RateLimiter,
    enforce_login_rate_limit,
    enforce_register_rate_limit,
    get_rate_limiter,
)
from server.repositories.mongo import get_database
from server.schemas import AuthResponse, LoginRequest, RegisterRequest, UserPublic

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Database = Depends(get_database),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> AuthResponse:
    """Create a user account and start an authenticated HttpOnly cookie session."""
    enforce_register_rate_limit(request, payload.email, limiter)
    try:
        user = create_user_account(db, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    token = create_session(db, user.id)
    set_session_cookie(response, request, token)
    return AuthResponse(token=token, user=user)


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Database = Depends(get_database),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> AuthResponse:
    """Authenticate an existing user and issue a fresh HttpOnly cookie session."""
    enforce_login_rate_limit(request, payload.email, limiter)
    user = authenticate_user(db, payload.email, payload.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_session(db, user.id)
    set_session_cookie(response, request, token)
    return AuthResponse(token=token, user=user)


@router.get("/me", response_model=UserPublic)
def read_current_user(
    current_user: UserPublic = Depends(get_current_user),
) -> UserPublic:
    """Return the currently authenticated user's profile."""
    return current_user


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    db: Database = Depends(get_database),
    _current_user: UserPublic = Depends(get_current_user),
) -> dict[str, str]:
    """Revoke the active session token and clear the session cookie."""
    raw_token = extract_auth_token(request)
    revoke_session(db, raw_token)
    clear_session_cookie(response, request)
    return {"status": "logged_out"}
