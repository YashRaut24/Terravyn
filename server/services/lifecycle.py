from datetime import datetime, timezone

from fastapi import HTTPException, status
from pymongo import ReturnDocument
from pymongo.database import Database

from server.repositories.analyses import (
    _deserialize_analysis,
    load_analysis,
    load_traces,
)
from server.repositories.mongo import ANALYSES_COLLECTION
from server.schemas import Analysis, TraceEvent

TERMINAL_RUN_STATUSES = {
    "awaiting_approval",
    "approved",
    "rejected",
    "cancelled",
    "failed",
}


def apply_approval(
    analysis: Analysis,
    note: str | None = None,
    approved_region: str | None = None,
) -> TraceEvent:
    """Transition an awaiting_approval analysis to approved and record a decision trace."""
    if analysis.status != "awaiting_approval":
        raise ValueError(
            f"Analysis cannot be approved from status {analysis.status!r}; "
            "expected 'awaiting_approval'."
        )

    if approved_region is not None and approved_region not in analysis.regions:
        raise LookupError(
            f"Approved region {approved_region!r} is not in requested regions: "
            f"{analysis.regions}"
        )

    selected_region = approved_region
    if selected_region is None:
        if analysis.report is not None:
            selected_region = analysis.report.recommended_region
        elif analysis.comparison is not None:
            selected_region = analysis.comparison.recommended_region

    approved_at = datetime.now(timezone.utc)
    analysis.status = "approved"
    analysis.approved_at = approved_at
    analysis.approval_note = note
    analysis.approved_region = selected_region

    next_seq = (analysis.trace[-1].seq + 1) if analysis.trace else 1
    suffix = f" for {selected_region}" if selected_region else ""
    event = TraceEvent(
        seq=next_seq,
        kind="decision",
        stage="user_approved",
        region=selected_region,
        summary=f"Analysis approved by user{suffix}.",
        details={
            "approved_at": approved_at.isoformat(),
            "approval_note": note,
            "approved_region": selected_region,
        },
    )
    analysis.trace.append(event)
    return event


def apply_rejection(
    analysis: Analysis,
    reason: str | None = None,
) -> TraceEvent:
    """Transition an awaiting_approval analysis to rejected and record a decision trace."""
    if analysis.status != "awaiting_approval":
        raise ValueError(
            f"Analysis cannot be rejected from status {analysis.status!r}; "
            "expected 'awaiting_approval'."
        )

    rejected_at = datetime.now(timezone.utc)
    analysis.status = "rejected"
    analysis.rejected_at = rejected_at
    analysis.rejection_reason = reason

    next_seq = (analysis.trace[-1].seq + 1) if analysis.trace else 1
    event = TraceEvent(
        seq=next_seq,
        kind="decision",
        stage="user_rejected",
        summary="Analysis rejected by user.",
        details={
            "rejected_at": rejected_at.isoformat(),
            "rejection_reason": reason,
        },
    )
    analysis.trace.append(event)
    return event


def atomic_transition_analysis(
    db: Database,
    analysis_id: str,
    owner_id: str,
    *,
    allowed_statuses: list[str] | tuple[str, ...] | set[str],
    updates: dict[str, object],
    conflict_message: str,
) -> Analysis:
    """Atomically transition an owned analysis only if its current status is allowed."""
    status_list = list(allowed_statuses)
    status_filter: object = (
        status_list[0] if len(status_list) == 1 else {"$in": status_list}
    )
    updated_doc = db[ANALYSES_COLLECTION].find_one_and_update(
        {
            "id": analysis_id,
            "owner_id": owner_id,
            "status": status_filter,
        },
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    if updated_doc is None:
        latest = load_analysis(db, analysis_id)
        if latest is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Analysis not found",
            )
        if latest.owner_id != owner_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this analysis",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=conflict_message.format(status=latest.status),
        )

    updated = _deserialize_analysis(updated_doc)
    updated.trace = load_traces(db, analysis_id)
    return updated
