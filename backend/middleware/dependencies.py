from fastapi import HTTPException, Request, status
from pymongo.database import Database
from backend.models.analyses import load_analysis
from backend.models.workspaces import get_workspace_role
from backend.models.schemas import Analysis, UserPublic
from backend.services.event_broker import AnalysisEventBroker


def load_owned_analysis(
    db: Database,
    analysis_id: str,
    current_user: UserPublic,
) -> Analysis:
    """Fetch an analysis by ID and verify it belongs to the authenticated user."""
    analysis = load_analysis(db, analysis_id)
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )
    if analysis.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this analysis",
        )
    return analysis


def load_accessible_analysis(
    db: Database,
    analysis_id: str,
    current_user: UserPublic,
    *,
    require_approver: bool = False,
) -> tuple[Analysis, str]:
    """Fetch an analysis accessible by its owner or a member of its team workspace."""
    analysis = load_analysis(db, analysis_id)
    if analysis is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )
    if analysis.owner_id == current_user.id:
        return analysis, "owner"

    if analysis.workspace_id:
        role = get_workspace_role(
            db,
            workspace_id=analysis.workspace_id,
            user_id=current_user.id,
        )
        if role is not None:
            if require_approver and role not in {"owner", "approver"}:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Approver or owner role is required for this action.",
                )
            return analysis, role

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have access to this analysis",
    )


def get_event_broker(request: Request) -> AnalysisEventBroker:
    """Resolve or lazily initialize the SSE event broker on app state."""
    broker = getattr(request.app.state, "event_broker", None)
    if broker is None:
        db = getattr(request.app.state, "database", None)
        broker = AnalysisEventBroker(db=db)
        request.app.state.event_broker = broker
    return broker
