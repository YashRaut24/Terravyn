"""Public read-only routes for tokenized expiring analysis share snapshots."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pymongo.database import Database
from server.repositories.mongo import get_database
from server.repositories.shares import get_shared_snapshot
from server.schemas import SharedAnalysisSnapshot

router = APIRouter(prefix="/shared", tags=["shared"])


@router.get("/{token}", response_model=SharedAnalysisSnapshot)
def read_shared_snapshot(
    token: str,
    response: Response,
    db: Database = Depends(get_database),
) -> SharedAnalysisSnapshot:
    """Return a public read-only snapshot for a valid, unexpired share token."""
    snapshot = get_shared_snapshot(db, token)
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shared report link is invalid, expired, or has been revoked.",
        )
    response.headers["Cache-Control"] = "no-store"
    return snapshot
