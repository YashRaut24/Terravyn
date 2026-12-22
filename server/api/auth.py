import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pymongo.database import Database
from server.auth import (
    authenticate_user,
    change_user_password,
    clear_session_cookie,
    create_action_token,
    create_session,
    create_user_account,
    delete_user_account,
    export_user_data,
    extract_auth_token,
    find_user_by_email,
    get_current_user,
    hash_session_token,
    list_user_sessions,
    reset_user_password,
    revoke_other_user_sessions,
    revoke_session,
    revoke_user_session_by_id,
    set_session_cookie,
    update_user_name,
    verify_user_email,
)
from server.mailer import get_public_app_url, send_auth_email, should_expose_dev_tokens
from server.notifications import (
    get_notification_preferences,
    save_notification_preferences,
    send_test_notification,
)
from server.rate_limit import (
    RateLimiter,
    enforce_email_verify_rate_limit,
    enforce_login_rate_limit,
    enforce_password_reset_rate_limit,
    enforce_register_rate_limit,
    get_rate_limiter,
    get_user_quota_status,
)
from server.repositories.mongo import get_database
from server.schemas import (
    ActionStatusResponse,
    AuthResponse,
    ChangePasswordRequest,
    ConfirmTokenRequest,
    DeleteAccountRequest,
    ForgotPasswordRequest,
    LoginRequest,
    NotificationPreferencesRequest,
    NotificationPreferencesResponse,
    NotificationTestResponse,
    RegisterRequest,
    ResetPasswordRequest,
    SessionSummary,
    UpdateProfileRequest,
    UserPublic,
    UserQuotaResponse,
)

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


@router.post("/request-email-verification", response_model=ActionStatusResponse)
def request_email_verification(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> ActionStatusResponse:
    """Issue a single-use email verification token and send verification link."""
    enforce_email_verify_rate_limit(request, current_user.id, limiter)
    if current_user.email_verified:
        return ActionStatusResponse(
            status="already_verified",
            message="Your email address is already verified.",
        )

    raw_token = create_action_token(
        db,
        user_id=current_user.id,
        purpose="email_verification",
        ttl_hours=24,
    )
    verify_url = f"{get_public_app_url()}/verify-email?token={raw_token}"
    send_auth_email(
        to_email=current_user.email,
        subject="Verify your Terravyn email address",
        body=(
            f"Hello {current_user.name},\n\n"
            "Please verify your email address for Terravyn using the link below "
            "(expires in 24 hours):\n\n"
            f"{verify_url}\n\n"
            f"Verification token: {raw_token}\n"
        ),
    )
    return ActionStatusResponse(
        status="verification_sent",
        message="Verification instructions have been sent to your email address.",
        dev_token=raw_token if should_expose_dev_tokens() else None,
    )


@router.post("/verify-email", response_model=UserPublic)
def verify_email(
    payload: ConfirmTokenRequest,
    db: Database = Depends(get_database),
) -> UserPublic:
    """Confirm a single-use email verification token."""
    user = verify_user_email(db, payload.token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token.",
        )
    return user


@router.post("/forgot-password", response_model=ActionStatusResponse)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: Database = Depends(get_database),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> ActionStatusResponse:
    """Start password reset without revealing whether an account exists."""
    enforce_password_reset_rate_limit(request, payload.email, limiter)
    dev_token: str | None = None
    user = find_user_by_email(db, payload.email)
    if user is not None:
        raw_token = create_action_token(
            db,
            user_id=user.id,
            purpose="password_reset",
            ttl_hours=1,
        )
        reset_url = f"{get_public_app_url()}/?reset_token={raw_token}"
        send_auth_email(
            to_email=user.email,
            subject="Reset your Terravyn password",
            body=(
                f"Hello {user.name},\n\n"
                "A password reset was requested for your Terravyn account. "
                "Use the link below within 1 hour:\n\n"
                f"{reset_url}\n\n"
                f"Reset token: {raw_token}\n\n"
                "If you did not request this, you can safely ignore this email."
            ),
        )
        if should_expose_dev_tokens():
            dev_token = raw_token

    return ActionStatusResponse(
        status="reset_requested",
        message="If an account matches that email, password reset instructions have been sent.",
        dev_token=dev_token,
    )


@router.post("/reset-password", response_model=ActionStatusResponse)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    response: Response,
    db: Database = Depends(get_database),
) -> ActionStatusResponse:
    """Reset a user's password with a valid single-use token and revoke all sessions."""
    ok = reset_user_password(db, payload.token, payload.new_password)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )
    clear_session_cookie(response, request)
    return ActionStatusResponse(
        status="password_reset",
        message="Your password has been updated. Please sign in with your new password.",
    )


@router.get("/export")
def export_my_data(
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> Response:
    """Export all personal and research data owned by the authenticated user as JSON."""
    payload = export_user_data(db, current_user.id)
    body = json.dumps(payload, indent=2, default=str)
    return Response(
        content=body,
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="terravyn-data-export.json"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/delete-account", response_model=ActionStatusResponse)
def delete_my_account(
    payload: DeleteAccountRequest,
    request: Request,
    response: Response,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> ActionStatusResponse:
    """Verify password and permanently delete the user account and all owned data."""
    deleted = delete_user_account(db, current_user.id, payload.password)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Incorrect password. Account was not deleted.",
        )
    clear_session_cookie(response, request)
    return ActionStatusResponse(
        status="account_deleted",
        message="Your account and associated data have been permanently deleted.",
    )


@router.patch("/profile", response_model=UserPublic)
def update_profile(
    payload: UpdateProfileRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> UserPublic:
    """Update the authenticated user's display name."""
    updated = update_user_name(db, current_user.id, payload.name)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User account not found.",
        )
    return updated


@router.post("/change-password", response_model=ActionStatusResponse)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> ActionStatusResponse:
    """Verify current password, update password hash, and sign out other sessions."""
    raw_token = extract_auth_token(request)
    token_hash = hash_session_token(raw_token) if raw_token else None
    changed = change_user_password(
        db,
        user_id=current_user.id,
        current_password=payload.current_password,
        new_password=payload.new_password,
        keep_token_hash=token_hash,
    )
    if not changed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Current password is incorrect.",
        )
    return ActionStatusResponse(
        status="password_changed",
        message="Password updated. All other active sessions have been revoked.",
    )


@router.get("/quota", response_model=UserQuotaResponse)
def read_user_quota(
    current_user: UserPublic = Depends(get_current_user),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> UserQuotaResponse:
    """Return current rate-limit usage vs configured quotas for the current user."""
    data = get_user_quota_status(current_user.id, limiter)
    return UserQuotaResponse.model_validate(data)


@router.get("/sessions", response_model=list[SessionSummary])
def read_active_sessions(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> list[SessionSummary]:
    """List active sessions owned by the current user without leaking raw tokens."""
    current_hash = hash_session_token(extract_auth_token(request))
    rows = list_user_sessions(
        db,
        user_id=current_user.id,
        current_token_hash=current_hash,
    )
    return [SessionSummary.model_validate(row) for row in rows]


@router.delete("/sessions/{session_id}")
def delete_active_session(
    session_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> dict[str, str]:
    """Revoke a single active session owned by the current user."""
    revoked = revoke_user_session_by_id(
        db,
        user_id=current_user.id,
        session_id=session_id,
    )
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active session not found.",
        )
    return {"status": "revoked", "id": session_id}


@router.post("/sessions/revoke-others", response_model=ActionStatusResponse)
def revoke_other_sessions(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> ActionStatusResponse:
    """Revoke every active session owned by the user except the current one."""
    current_hash = hash_session_token(extract_auth_token(request))
    count = revoke_other_user_sessions(
        db,
        user_id=current_user.id,
        keep_token_hash=current_hash,
    )
    return ActionStatusResponse(
        status="sessions_revoked",
        message=f"Signed out {count} other active session(s).",
    )


@router.get("/notifications", response_model=NotificationPreferencesResponse)
def read_notifications(
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> NotificationPreferencesResponse:
    """Return the authenticated user's email/webhook notification settings."""
    return get_notification_preferences(db, current_user.id)


@router.put("/notifications", response_model=NotificationPreferencesResponse)
def update_notifications(
    payload: NotificationPreferencesRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> NotificationPreferencesResponse:
    """Save email and SSRF-validated webhook notification settings."""
    try:
        return save_notification_preferences(db, current_user.id, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post("/notifications/test", response_model=NotificationTestResponse)
def test_notifications(
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> NotificationTestResponse:
    """Send a test notification to configured email/webhook destinations."""
    return send_test_notification(db, current_user)
