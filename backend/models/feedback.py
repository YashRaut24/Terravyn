"""Repository helpers for report-level votes and per-claim quality disputes."""

from datetime import UTC, datetime
from typing import Literal, cast

from pymongo import ReturnDocument
from pymongo.database import Database
from backend.config.database import REPORT_FEEDBACK_COLLECTION
from backend.models.schemas import AnalysisFeedbackResponse, ClaimDisputeRecord


def _parse_dt(raw: object) -> datetime:
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=UTC) if raw.tzinfo is None else raw.astimezone(UTC)
    if isinstance(raw, str):
        try:
            parsed = datetime.fromisoformat(raw)
            return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


def upsert_report_vote(
    db: Database,
    *,
    owner_id: str,
    analysis_id: str,
    vote: Literal["up", "down", "clear"],
    note: str | None = None,
) -> AnalysisFeedbackResponse:
    """Save or clear a thumbs up/down vote on an analysis report."""
    query = {
        "owner_id": owner_id,
        "analysis_id": analysis_id,
        "target_key": "report",
    }
    if vote == "clear":
        db[REPORT_FEEDBACK_COLLECTION].delete_one(query)
    else:
        db[REPORT_FEEDBACK_COLLECTION].find_one_and_update(
            query,
            {
                "$set": {
                    "target_type": "report",
                    "value": vote,
                    "note": (note or "").strip() or None,
                    "updated_at": datetime.now(UTC),
                }
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    return get_analysis_feedback(db, owner_id=owner_id, analysis_id=analysis_id)


def upsert_claim_dispute(
    db: Database,
    *,
    owner_id: str,
    analysis_id: str,
    finding_id: str,
    reason: Literal["inaccurate", "stale", "unsupported", "clear"],
    note: str | None = None,
) -> AnalysisFeedbackResponse:
    """Flag or clear a per-claim dispute ('inaccurate', 'stale', 'unsupported')."""
    cleaned_id = finding_id.strip()
    query = {
        "owner_id": owner_id,
        "analysis_id": analysis_id,
        "target_key": f"claim:{cleaned_id}",
    }
    if reason == "clear":
        db[REPORT_FEEDBACK_COLLECTION].delete_one(query)
    else:
        db[REPORT_FEEDBACK_COLLECTION].find_one_and_update(
            query,
            {
                "$set": {
                    "target_type": "claim",
                    "finding_id": cleaned_id,
                    "value": reason,
                    "note": (note or "").strip() or None,
                    "updated_at": datetime.now(UTC),
                }
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
    return get_analysis_feedback(db, owner_id=owner_id, analysis_id=analysis_id)


def get_analysis_feedback(
    db: Database,
    *,
    owner_id: str,
    analysis_id: str,
) -> AnalysisFeedbackResponse:
    """Return report vote and per-claim disputes recorded by the owning user."""
    docs = list(
        db[REPORT_FEEDBACK_COLLECTION].find(
            {"owner_id": owner_id, "analysis_id": analysis_id}
        )
    )
    report_vote: Literal["up", "down"] | None = None
    claim_disputes: dict[str, ClaimDisputeRecord] = {}
    for doc in docs:
        target_type = doc.get("target_type")
        value = doc.get("value")
        if target_type == "report" and value in {"up", "down"}:
            report_vote = cast(Literal["up", "down"], value)
        elif target_type == "claim" and value in {"inaccurate", "stale", "unsupported"}:
            fid = str(doc.get("finding_id") or "")
            if fid:
                claim_disputes[fid] = ClaimDisputeRecord(
                    finding_id=fid,
                    reason=cast(Literal["inaccurate", "stale", "unsupported"], value),
                    note=str(doc["note"]) if doc.get("note") else None,
                    updated_at=_parse_dt(doc.get("updated_at")),
                )
    return AnalysisFeedbackResponse(
        report_vote=report_vote,
        claim_disputes=claim_disputes,
    )


def get_quality_metrics_summary(
    db: Database,
    owner_id: str | None = None,
) -> dict[str, int]:
    """Aggregate report thumbs up/down and claim dispute counts for observability."""
    query: dict[str, object] = {}
    if owner_id is not None:
        query["owner_id"] = owner_id
    thumbs_up = 0
    thumbs_down = 0
    disputed_claims = 0
    inaccurate = 0
    stale = 0
    for doc in db[REPORT_FEEDBACK_COLLECTION].find(query):
        t_type = doc.get("target_type")
        val = doc.get("value")
        if t_type == "report":
            if val == "up":
                thumbs_up += 1
            elif val == "down":
                thumbs_down += 1
        elif t_type == "claim":
            disputed_claims += 1
            if val == "inaccurate":
                inaccurate += 1
            elif val == "stale":
                stale += 1
    return {
        "feedback_thumbs_up": thumbs_up,
        "feedback_thumbs_down": thumbs_down,
        "disputed_claims_count": disputed_claims,
        "disputed_inaccurate_count": inaccurate,
        "disputed_stale_count": stale,
    }
