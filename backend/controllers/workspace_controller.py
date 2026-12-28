"""Authenticated routes for team workspaces, RBAC members, and shared analyses."""

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.database import Database
from backend.middleware.dependencies import load_owned_analysis
from backend.middleware.auth import get_current_user
from backend.models.analyses import save_analysis
from backend.config.database import get_database
from backend.models.workspaces import (
    add_workspace_member,
    create_workspace,
    get_workspace_role,
    list_user_workspaces,
    list_workspace_analyses,
    remove_workspace_member,
    update_workspace_member_role,
)
from backend.models.schemas import (
    AddWorkspaceMemberRequest,
    Analysis,
    AnalysisSummary,
    CreateWorkspaceRequest,
    UpdateWorkspaceMemberRoleRequest,
    UserPublic,
    WorkspaceSummary,
)

def create_team_workspace(
    payload: CreateWorkspaceRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> WorkspaceSummary:
    """Create a new team workspace owned by the current user."""
    return create_workspace(db, name=payload.name, owner=current_user)

def list_my_workspaces(
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> list[WorkspaceSummary]:
    """List workspaces where the authenticated user is owner or member."""
    return list_user_workspaces(db, current_user.id)

def invite_member(
    workspace_id: str,
    payload: AddWorkspaceMemberRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> WorkspaceSummary:
    """Invite an existing Terravyn user by email into the workspace (owner only)."""
    try:
        return add_workspace_member(
            db,
            workspace_id=workspace_id,
            actor_id=current_user.id,
            email=payload.email,
            role=payload.role,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

def change_member_role(
    workspace_id: str,
    member_user_id: str,
    payload: UpdateWorkspaceMemberRoleRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> WorkspaceSummary:
    """Update a workspace member's role between approver and viewer (owner only)."""
    try:
        return update_workspace_member_role(
            db,
            workspace_id=workspace_id,
            actor_id=current_user.id,
            member_user_id=member_user_id,
            role=payload.role,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

def remove_member(
    workspace_id: str,
    member_user_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> WorkspaceSummary:
    """Remove a member from a workspace (owner only)."""
    try:
        return remove_workspace_member(
            db,
            workspace_id=workspace_id,
            actor_id=current_user.id,
            member_user_id=member_user_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

def attach_analysis_to_workspace(
    workspace_id: str,
    analysis_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> Analysis:
    """Share an owned analysis with a team workspace the caller belongs to."""
    analysis = load_owned_analysis(db, analysis_id, current_user)
    role = get_workspace_role(db, workspace_id=workspace_id, user_id=current_user.id)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must be a member of this workspace to share analyses into it.",
        )
    analysis.workspace_id = workspace_id
    save_analysis(db, analysis, sync_traces=False)
    return analysis

def get_workspace_analyses(
    workspace_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> list[AnalysisSummary]:
    """List analyses shared inside a workspace the authenticated user belongs to."""
    role = get_workspace_role(db, workspace_id=workspace_id, user_id=current_user.id)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this workspace.",
        )
    return list_workspace_analyses(db, workspace_id=workspace_id)
