from fastapi import HTTPException, Request, status
from pymongo.database import Database

from server.repositories.analyses import load_analysis
from server.schemas import Analysis, UserPublic
from server.services.event_broker import AnalysisEventBroker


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


def get_event_broker(request: Request) -> AnalysisEventBroker:
    """Resolve or lazily initialize the SSE event broker on app state."""
    broker = getattr(request.app.state, "event_broker", None)
    if broker is None:
        db = getattr(request.app.state, "database", None)
        broker = AnalysisEventBroker(db=db)
        request.app.state.event_broker = broker
    return broker
