"""Repository helpers for tokenized, expiring read-only analysis share snapshots."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from pymongo.database import Database
from backend.services.mailer import get_public_app_url
from backend.config.database import SHARE_LINKS_COLLECTION
from backend.models.schemas import (
    Analysis,
    SharedAnalysisSnapshot,
    ShareLinkListItem,
    ShareLinkResponse,
)


def hash_share_token(raw_token: str) -> str:
    """Hash an opaque share token with SHA-256 before storing or querying."""
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


def _parse_utc(raw: object) -> datetime | None:
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=UTC) if raw.tzinfo is None else raw.astimezone(UTC)
    if isinstance(raw, str):
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            return None
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    return None


def create_share_link(
    db: Database,
    *,
    analysis: Analysis,
    owner_id: str,
    expires_in_hours: int = 168,
) -> ShareLinkResponse:
    """Persist an immutable, hashed, expiring public snapshot for an analysis."""
    share_id = str(uuid4())
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    expires_at = now + timedelta(hours=max(1, min(720, expires_in_hours)))

    snapshot = SharedAnalysisSnapshot(
        analysis_id=analysis.id,
        product=analysis.product,
        price_band=analysis.price_band,
        target_customer=analysis.target_customer,
        regions=list(analysis.regions),
        status=analysis.status,
        approved_region=analysis.approved_region,
        approved_at=analysis.approved_at,
        approval_note=analysis.approval_note,
        agent_states=analysis.agent_states,
        region_scores=analysis.region_scores,
        comparison=analysis.comparison,
        report=analysis.report,
        trace=analysis.trace,
        created_at=analysis.created_at,
        expires_at=expires_at,
    )

    db[SHARE_LINKS_COLLECTION].insert_one(
        {
            "id": share_id,
            "analysis_id": analysis.id,
            "owner_id": owner_id,
            "token_hash": hash_share_token(raw_token),
            "created_at": now,
            "expires_at": expires_at,
            "snapshot": snapshot.model_dump(mode="json"),
        }
    )

    return ShareLinkResponse(
        id=share_id,
        analysis_id=analysis.id,
        token=raw_token,
        share_url=f"{get_public_app_url()}/shared/{raw_token}",
        expires_at=expires_at,
        created_at=now,
    )


def list_share_links(
    db: Database,
    *,
    analysis_id: str,
    owner_id: str,
) -> list[ShareLinkListItem]:
    """List active (non-expired) share links owned by a user for an analysis."""
    now = datetime.now(UTC)
    docs = db[SHARE_LINKS_COLLECTION].find({"analysis_id": analysis_id, "owner_id": owner_id})
    items: list[ShareLinkListItem] = []
    for doc in docs:
        expires_at = _parse_utc(doc.get("expires_at"))
        created_at = _parse_utc(doc.get("created_at"))
        if expires_at is None or expires_at <= now or created_at is None:
            continue
        items.append(
            ShareLinkListItem(
                id=str(doc["id"]),
                analysis_id=str(doc["analysis_id"]),
                expires_at=expires_at,
                created_at=created_at,
            )
        )
    items.sort(key=lambda item: item.created_at, reverse=True)
    return items


def revoke_share_link(
    db: Database,
    *,
    analysis_id: str,
    share_id: str,
    owner_id: str,
) -> bool:
    """Revoke a share link belonging to the authenticated owner."""
    res = db[SHARE_LINKS_COLLECTION].delete_one(
        {"id": share_id, "analysis_id": analysis_id, "owner_id": owner_id}
    )
    return int(getattr(res, "deleted_count", 0)) > 0


def get_shared_snapshot(
    db: Database,
    raw_token: str,
) -> SharedAnalysisSnapshot | None:
    """Return a public read-only snapshot if the share token exists and is unexpired."""
    cleaned = raw_token.strip()
    if not cleaned:
        return None
    token_hash = hash_share_token(cleaned)
    doc = db[SHARE_LINKS_COLLECTION].find_one({"token_hash": token_hash})
    if doc is None:
        return None
    expires_at = _parse_utc(doc.get("expires_at"))
    if expires_at is None or expires_at <= datetime.now(UTC):
        db[SHARE_LINKS_COLLECTION].delete_one({"token_hash": token_hash})
        return None
    raw_snapshot = doc.get("snapshot")
    if not isinstance(raw_snapshot, dict):
        return None
    return SharedAnalysisSnapshot.model_validate(raw_snapshot)
