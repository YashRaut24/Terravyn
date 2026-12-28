"""FastAPI route definitions delegating to backend.controllers.auth_controller."""

from fastapi import APIRouter, Depends, status
from backend.controllers import auth_controller
from backend.models.schemas import ActionStatusResponse, AuthResponse, NotificationPreferencesResponse, NotificationTestResponse, SessionSummary, UserPublic, UserQuotaResponse

router = APIRouter(prefix="/auth", tags=["auth"])

router.add_api_route('/register', auth_controller.register, methods=["POST"], response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
router.add_api_route('/login', auth_controller.login, methods=["POST"], response_model=AuthResponse)
router.add_api_route('/me', auth_controller.read_current_user, methods=["GET"], response_model=UserPublic)
router.add_api_route('/logout', auth_controller.logout, methods=["POST"])
router.add_api_route('/request-email-verification', auth_controller.request_email_verification, methods=["POST"], response_model=ActionStatusResponse)
router.add_api_route('/verify-email', auth_controller.verify_email, methods=["POST"], response_model=UserPublic)
router.add_api_route('/forgot-password', auth_controller.forgot_password, methods=["POST"], response_model=ActionStatusResponse)
router.add_api_route('/reset-password', auth_controller.reset_password, methods=["POST"], response_model=ActionStatusResponse)
router.add_api_route('/export', auth_controller.export_my_data, methods=["GET"])
router.add_api_route('/delete-account', auth_controller.delete_my_account, methods=["POST"], response_model=ActionStatusResponse)
router.add_api_route('/profile', auth_controller.update_profile, methods=["PATCH"], response_model=UserPublic)
router.add_api_route('/change-password', auth_controller.change_password, methods=["POST"], response_model=ActionStatusResponse)
router.add_api_route('/quota', auth_controller.read_user_quota, methods=["GET"], response_model=UserQuotaResponse)
router.add_api_route('/sessions', auth_controller.read_active_sessions, methods=["GET"], response_model=list[SessionSummary])
router.add_api_route('/sessions/{session_id}', auth_controller.delete_active_session, methods=["DELETE"])
router.add_api_route('/sessions/revoke-others', auth_controller.revoke_other_sessions, methods=["POST"], response_model=ActionStatusResponse)
router.add_api_route('/notifications', auth_controller.read_notifications, methods=["GET"], response_model=NotificationPreferencesResponse)
router.add_api_route('/notifications', auth_controller.update_notifications, methods=["PUT"], response_model=NotificationPreferencesResponse)
router.add_api_route('/notifications/test', auth_controller.test_notifications, methods=["POST"], response_model=NotificationTestResponse)
