"""FastAPI route definitions delegating to backend.controllers.workspace_controller."""

from fastapi import APIRouter, Depends, status
from backend.controllers import workspace_controller
from backend.middleware.auth import get_current_user
from backend.models.schemas import Analysis, AnalysisSummary, WorkspaceSummary

router = APIRouter(
    prefix="/workspaces",
    tags=["workspaces"],
    dependencies=[Depends(get_current_user)],
)

router.add_api_route('', workspace_controller.create_team_workspace, methods=["POST"], response_model=WorkspaceSummary, status_code=status.HTTP_201_CREATED)
router.add_api_route('', workspace_controller.list_my_workspaces, methods=["GET"], response_model=list[WorkspaceSummary])
router.add_api_route('/{workspace_id}/members', workspace_controller.invite_member, methods=["POST"], response_model=WorkspaceSummary)
router.add_api_route('/{workspace_id}/members/{member_user_id}', workspace_controller.change_member_role, methods=["PATCH"], response_model=WorkspaceSummary)
router.add_api_route('/{workspace_id}/members/{member_user_id}', workspace_controller.remove_member, methods=["DELETE"], response_model=WorkspaceSummary)
router.add_api_route('/{workspace_id}/analyses/{analysis_id}/share', workspace_controller.attach_analysis_to_workspace, methods=["POST"], response_model=Analysis)
router.add_api_route('/{workspace_id}/analyses', workspace_controller.get_workspace_analyses, methods=["GET"], response_model=list[AnalysisSummary])
