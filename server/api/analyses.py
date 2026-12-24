import asyncio
import logging
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from pymongo.database import Database
from server.api.dependencies import (
    get_event_broker,
    load_accessible_analysis,
    load_owned_analysis,
)
from server.auth import SESSION_COOKIE_NAME, get_current_user, get_user_for_token
from server.services.comment_ws import comment_ws_manager
from server.job_queue import enqueue_analysis_job, get_worker_mode
from server.rate_limit import (
    enforce_create_rate_limit,
    enforce_what_if_rate_limit,
)
from server.repositories.analyses import (
    delete_analysis_from_db,
    get_observability_summary_from_db,
    list_analysis_summaries_from_db,
    load_traces,
    save_analysis,
    save_trace_event,
)
from server.repositories.events import (
    load_stream_bootstrap_async,
    poll_stream_state_async,
)
from server.repositories.feedback import (
    get_analysis_feedback,
    get_quality_metrics_summary,
    upsert_claim_dispute,
    upsert_report_vote,
)
from server.repositories.mongo import (
    ANALYSIS_JOBS_COLLECTION,
    get_database,
    get_default_database,
)
from server.repositories.shares import (
    create_share_link,
    list_share_links,
    revoke_share_link,
)
from server.repositories.workspaces import (
    add_analysis_comment,
    delete_analysis_comment,
    list_analysis_comments,
)
from server.schemas import (
    Analysis,
    AnalysisComment,
    AnalysisFeedbackResponse,
    AnalysisListResponse,
    AnalysisStatus,
    ApproveAnalysisRequest,
    ClaimDisputeRequest,
    CreateAnalysisRequest,
    CreateCommentRequest,
    CreateShareLinkRequest,
    ObservabilitySummary,
    RejectAnalysisRequest,
    ReportFeedbackRequest,
    RerunAnalysisRequest,
    ShareLinkListItem,
    ShareLinkResponse,
    TraceEvent,
    TraceKind,
    UpdateScoringWeightsRequest,
    UserPublic,
    WhatIfPriceRequest,
    WhatIfResponse,
)
from server.documents import list_user_documents
from server.comparison import compare_regions
from server.scoring import reweight_region_score, simulate_what_if_pricing
from server.services.analysis_runner import claim_and_execute_analysis
from server.services.error_mapping import sanitize_analysis_error
from server.services.event_broker import (
    AnalysisEventBroker,
    format_sse,
    parse_last_event_seq,
    trace_sse_payload,
)
from server.services.lifecycle import (
    TERMINAL_RUN_STATUSES,
    atomic_transition_analysis,
)
from server.web_tools import search_cache_context

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/analyses",
    tags=["analyses"],
    dependencies=[Depends(get_current_user)],
)
ws_router = APIRouter(
    prefix="/analyses",
    tags=["analyses"],
)


@router.post(
    "",
    response_model=Analysis,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_create_rate_limit)],
)
def create_analysis(
    payload: CreateAnalysisRequest,
    background_tasks: BackgroundTasks,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Create a new analysis, persist a durable queue job, and dispatch execution."""
    validated_doc_ids: list[str] = []
    if payload.document_ids:
        owned_ids = {doc.id for doc in list_user_documents(db, current_user.id)}
        unknown = [doc_id for doc_id in payload.document_ids if doc_id not in owned_ids]
        if unknown:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="One or more attached documents were not found.",
            )
        validated_doc_ids = list(dict.fromkeys(payload.document_ids))

    analysis = Analysis(
        owner_id=current_user.id,
        product=payload.product,
        price_band=payload.price_band,
        target_customer=payload.target_customer,
        regions=payload.regions,
        scoring_weights=payload.scoring_weights,
        document_ids=validated_doc_ids,
        status="pending",
    )
    save_analysis(db, analysis)
    enqueue_analysis_job(db, analysis.id)
    if get_worker_mode() == "embedded":
        background_tasks.add_task(claim_and_execute_analysis, analysis.id, db, broker)
    return analysis


@router.get("", response_model=AnalysisListResponse)
def list_analyses(
    status_filter: AnalysisStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> AnalysisListResponse:
    """List paginated analysis summaries owned by the current user, newest first."""
    try:
        return list_analysis_summaries_from_db(
            db,
            status_filter=status_filter,
            limit=limit,
            cursor=cursor,
            owner_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get("/observability", response_model=ObservabilitySummary)
def get_observability(
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> ObservabilitySummary:
    """Return aggregated token-cost, cache-hit, latency, and quality feedback metrics."""
    summary = get_observability_summary_from_db(db, owner_id=current_user.id)
    quality = get_quality_metrics_summary(db, owner_id=current_user.id)
    return summary.model_copy(update=quality)


@router.get("/{analysis_id}", response_model=Analysis)
def get_analysis(
    analysis_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> Analysis:
    """Fetch a single analysis owned by or shared with the current user."""
    analysis, _role = load_accessible_analysis(db, analysis_id, current_user)
    return analysis


@router.get("/{analysis_id}/traces", response_model=list[TraceEvent])
def get_analysis_traces(
    analysis_id: str,
    kind: TraceKind | None = Query(default=None),
    after_seq: int = Query(default=0, ge=0),
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> list[TraceEvent]:
    """Fetch persisted trace events for an owned or team-shared analysis."""
    load_accessible_analysis(db, analysis_id, current_user)
    return load_traces(db, analysis_id, kind=kind, after_seq=after_seq)


@router.get("/{analysis_id}/stream")
async def stream_analysis(
    analysis_id: str,
    request: Request,
    after_seq: int = Query(default=0, ge=0),
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> StreamingResponse:
    """Stream live status and trace events (plan, action, observation, decision) over SSE."""
    await asyncio.to_thread(load_owned_analysis, db, analysis_id, current_user)

    start_after_seq = parse_last_event_seq(request, after_seq)
    try:
        poll_interval = max(
            0.05,
            float(os.getenv("SSE_POLL_INTERVAL_SECONDS", "0.25").strip()),
        )
    except ValueError:
        poll_interval = 0.25

    async def event_generator() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        queue = broker.subscribe(analysis_id, loop)
        last_sent_seq = start_after_seq
        last_stream_seq = 0
        idle_polls = 0
        try:
            current, last_stream_seq = await load_stream_bootstrap_async(db, analysis_id)
            if current is None:
                yield format_sse(
                    "error",
                    {
                        "id": analysis_id,
                        "status": "failed",
                        "error_code": "NOT_FOUND",
                        "error": "Analysis not found",
                    },
                )
                return

            yield format_sse("snapshot", current.model_dump(mode="json"))
            for item in current.trace:
                if item.seq > last_sent_seq:
                    yield format_sse(
                        item.kind,
                        trace_sse_payload(current.id, current.status, item),
                        event_id=item.seq,
                    )
                    last_sent_seq = item.seq

            if current.status in TERMINAL_RUN_STATUSES:
                yield format_sse(
                    "done",
                    {"id": current.id, "status": current.status},
                )
                return

            def is_terminal_event(name: str, payload: dict[str, object]) -> bool:
                ev_status = payload.get("status")
                return bool(
                    ev_status in TERMINAL_RUN_STATUSES
                    or name in {"report_completed", "error"}
                    or payload.get("stage") == "report_completed"
                )

            while True:
                if await request.is_disconnected():
                    break
                try:
                    event_name, data, queued_stream_seq = await asyncio.wait_for(
                        queue.get(),
                        timeout=poll_interval,
                    )
                except TimeoutError:
                    emitted_terminal = False
                    stream_events, refreshed = await poll_stream_state_async(
                        db,
                        analysis_id,
                        last_stream_seq,
                    )
                    for stream_seq, ev_name, ev_data in stream_events:
                        last_stream_seq = stream_seq
                        seq = ev_data.get("seq")
                        if isinstance(seq, int):
                            if seq <= last_sent_seq:
                                continue
                            last_sent_seq = seq
                            yield format_sse(ev_name, ev_data, event_id=seq)
                        else:
                            yield format_sse(ev_name, ev_data)
                        if is_terminal_event(ev_name, ev_data):
                            yield format_sse(
                                "done",
                                {"id": analysis_id, "status": ev_data.get("status")},
                            )
                            emitted_terminal = True
                            break
                    if emitted_terminal:
                        break

                    if refreshed is None:
                        break
                    for item in refreshed.trace:
                        if item.seq > last_sent_seq:
                            yield format_sse(
                                item.kind,
                                trace_sse_payload(
                                    refreshed.id,
                                    refreshed.status,
                                    item,
                                ),
                                event_id=item.seq,
                            )
                            last_sent_seq = item.seq
                    if refreshed.status in TERMINAL_RUN_STATUSES:
                        yield format_sse(
                            "snapshot",
                            refreshed.model_dump(mode="json"),
                        )
                        yield format_sse(
                            "done",
                            {"id": refreshed.id, "status": refreshed.status},
                        )
                        break

                    idle_polls += 1
                    if idle_polls * poll_interval >= 1.0:
                        idle_polls = 0
                        yield ": keepalive\n\n"
                    continue

                idle_polls = 0
                if queued_stream_seq is not None:
                    if queued_stream_seq <= last_stream_seq:
                        continue
                    last_stream_seq = queued_stream_seq

                seq = data.get("seq")
                if isinstance(seq, int):
                    if seq <= last_sent_seq:
                        continue
                    last_sent_seq = seq
                    yield format_sse(event_name, data, event_id=seq)
                else:
                    yield format_sse(event_name, data)

                if is_terminal_event(event_name, data):
                    yield format_sse(
                        "done",
                        {"id": analysis_id, "status": data.get("status")},
                    )
                    break
        finally:
            broker.unsubscribe(analysis_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{analysis_id}/approve", response_model=Analysis)
def approve_analysis(
    analysis_id: str,
    payload: ApproveAnalysisRequest | None = Body(default=None),
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Atomically approve an analysis (owner or workspace approver)."""
    analysis, actor_role = load_accessible_analysis(
        db,
        analysis_id,
        current_user,
        require_approver=True,
    )
    approved_region = payload.approved_region if payload else None
    note = payload.note if payload else None

    if analysis.status != "awaiting_approval":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Analysis cannot be approved from status {analysis.status!r}; "
                "expected 'awaiting_approval'."
            ),
        )
    if approved_region is not None and approved_region not in analysis.regions:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Approved region {approved_region!r} is not in requested regions: "
                f"{analysis.regions}"
            ),
        )

    selected_region = approved_region
    if selected_region is None:
        if analysis.report is not None:
            selected_region = analysis.report.recommended_region
        elif analysis.comparison is not None:
            selected_region = analysis.comparison.recommended_region

    approved_at = datetime.now(UTC)
    updated = atomic_transition_analysis(
        db,
        analysis_id,
        analysis.owner_id or current_user.id,
        allowed_statuses={"awaiting_approval"},
        updates={
            "status": "approved",
            "approved_at": approved_at.isoformat(),
            "approval_note": note,
            "approved_region": selected_region,
        },
        conflict_message=(
            "Analysis cannot be approved from status {status!r}; expected 'awaiting_approval'."
        ),
    )

    next_seq = (updated.trace[-1].seq + 1) if updated.trace else 1
    suffix = f" for {selected_region}" if selected_region else ""
    approval_event = TraceEvent(
        seq=next_seq,
        kind="decision",
        stage="user_approved",
        region=selected_region,
        summary=f"Analysis approved by {current_user.name} ({actor_role}){suffix}.",
        details={
            "approved_at": approved_at.isoformat(),
            "approval_note": note,
            "approved_region": selected_region,
        },
    )
    save_trace_event(db, updated.id, approval_event)
    updated.trace.append(approval_event)
    broker.publish(
        analysis_id,
        "decision",
        trace_sse_payload(updated.id, updated.status, approval_event),
        db=db,
    )
    broker.publish(
        analysis_id,
        "status_changed",
        {
            "id": updated.id,
            "status": updated.status,
            "approved_region": updated.approved_region,
            "analysis": updated.model_dump(mode="json"),
        },
        db=db,
    )
    return updated


@router.post("/{analysis_id}/reject", response_model=Analysis)
def reject_analysis(
    analysis_id: str,
    payload: RejectAnalysisRequest | None = Body(default=None),
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Atomically reject a completed analysis (owner or workspace approver)."""
    analysis, _actor_role = load_accessible_analysis(
        db,
        analysis_id,
        current_user,
        require_approver=True,
    )
    reason = payload.reason if payload else None
    rejected_at = datetime.now(UTC)
    updated = atomic_transition_analysis(
        db,
        analysis_id,
        analysis.owner_id or current_user.id,
        allowed_statuses={"awaiting_approval"},
        updates={
            "status": "rejected",
            "rejected_at": rejected_at.isoformat(),
            "rejection_reason": reason,
        },
        conflict_message=(
            "Analysis cannot be rejected from status {status!r}; expected 'awaiting_approval'."
        ),
    )

    next_seq = (updated.trace[-1].seq + 1) if updated.trace else 1
    rejection_event = TraceEvent(
        seq=next_seq,
        kind="decision",
        stage="user_rejected",
        summary="Analysis rejected by user.",
        details={
            "rejected_at": rejected_at.isoformat(),
            "rejection_reason": reason,
        },
    )
    save_trace_event(db, updated.id, rejection_event)
    updated.trace.append(rejection_event)
    broker.publish(
        analysis_id,
        "decision",
        trace_sse_payload(updated.id, updated.status, rejection_event),
        db=db,
    )
    broker.publish(
        analysis_id,
        "status_changed",
        {
            "id": updated.id,
            "status": updated.status,
            "analysis": updated.model_dump(mode="json"),
        },
        db=db,
    )
    return updated


@router.post("/{analysis_id}/cancel", response_model=Analysis)
def cancel_analysis(
    analysis_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Atomically cancel an active pending or running analysis."""
    cancelled_at = datetime.now(UTC)
    updated = atomic_transition_analysis(
        db,
        analysis_id,
        current_user.id,
        allowed_statuses={"pending", "running"},
        updates={
            "status": "cancelled",
            "error_code": "USER_CANCELLED",
            "error": "Analysis cancelled by user.",
        },
        conflict_message=(
            "Only pending or running analyses can be cancelled; current status is {status!r}."
        ),
    )

    next_seq = (updated.trace[-1].seq + 1) if updated.trace else 1
    cancel_event = TraceEvent(
        seq=next_seq,
        kind="decision",
        stage="user_cancelled",
        summary="Analysis cancelled by user.",
        details={"cancelled_at": cancelled_at.isoformat()},
    )
    db[ANALYSIS_JOBS_COLLECTION].update_one(
        {"analysis_id": updated.id},
        {
            "$set": {
                "status": "failed",
                "lease_expires_at": None,
                "updated_at": cancelled_at,
                "last_error_code": "USER_CANCELLED",
            }
        },
    )
    save_trace_event(db, updated.id, cancel_event)
    updated.trace.append(cancel_event)
    broker.publish(
        analysis_id,
        "decision",
        trace_sse_payload(updated.id, updated.status, cancel_event),
        db=db,
    )
    broker.publish(
        analysis_id,
        "status_changed",
        {
            "id": updated.id,
            "status": updated.status,
            "analysis": updated.model_dump(mode="json"),
        },
        db=db,
    )
    return updated


@router.post(
    "/{analysis_id}/rerun",
    response_model=Analysis,
    dependencies=[Depends(enforce_create_rate_limit)],
)
def rerun_analysis(
    analysis_id: str,
    payload: RerunAnalysisRequest,
    background_tasks: BackgroundTasks,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> Analysis:
    """Atomically re-run a non-active analysis from scratch with user feedback."""
    updated = atomic_transition_analysis(
        db,
        analysis_id,
        current_user.id,
        allowed_statuses=TERMINAL_RUN_STATUSES,
        updates={
            "status": "pending",
            "feedback": payload.feedback,
            "plan": None,
            "agent_states": {},
            "region_scores": {},
            "comparison": None,
            "report": None,
            "error": None,
            "error_code": None,
            "approved_at": None,
            "approved_region": None,
            "approval_note": None,
            "rejected_at": None,
            "rejection_reason": None,
        },
        conflict_message="Cannot re-run an active analysis; cancel it first.",
    )

    next_seq = (updated.trace[-1].seq + 1) if updated.trace else 1
    rerun_event = TraceEvent(
        seq=next_seq,
        kind="plan",
        stage="user_rerun_requested",
        summary="Re-running analysis with user feedback.",
        details={"feedback": payload.feedback},
    )
    save_trace_event(db, updated.id, rerun_event)
    updated.trace.append(rerun_event)
    enqueue_analysis_job(db, updated.id)
    if get_worker_mode() == "embedded":
        background_tasks.add_task(claim_and_execute_analysis, updated.id, db, broker)
    return updated


@router.delete("/{analysis_id}")
def delete_analysis(
    analysis_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> dict[str, str]:
    """Atomically delete a completed, failed, rejected, or cancelled analysis."""
    deleted = delete_analysis_from_db(
        db,
        analysis_id,
        owner_id=current_user.id,
        allowed_statuses=TERMINAL_RUN_STATUSES,
    )
    if not deleted:
        load_owned_analysis(db, analysis_id, current_user)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete an active analysis; cancel it first.",
        )

    return {"status": "deleted", "id": analysis_id}


@router.post(
    "/{analysis_id}/what-if",
    response_model=WhatIfResponse,
    dependencies=[Depends(enforce_what_if_rate_limit)],
)
def what_if_pricing(
    analysis_id: str,
    payload: WhatIfPriceRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
    broker: AnalysisEventBroker = Depends(get_event_broker),
) -> WhatIfResponse:
    """Re-research price-band competitors/channels, re-score, regenerate report, and optionally save."""
    analysis = load_owned_analysis(db, analysis_id, current_user)
    if analysis.status in {"pending", "running"} or not analysis.agent_states:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"What-if pricing requires completed research; current status is "
                f"{analysis.status!r}."
            ),
        )

    try:
        with search_cache_context(db):
            response, simulated = simulate_what_if_pricing(
                analysis,
                payload.price_band,
                re_research=payload.re_research,
                regenerate_report=payload.regenerate_report,
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("What-if pricing failed for %s", analysis_id)
        error_code, safe_error = sanitize_analysis_error(exc)
        status_code = (
            status.HTTP_502_BAD_GATEWAY
            if error_code.startswith("UPSTREAM_")
            else status.HTTP_500_INTERNAL_SERVER_ERROR
        )
        raise HTTPException(
            status_code=status_code,
            detail=f"[{error_code}] {safe_error}",
        ) from exc

    if payload.save:
        applied_at = datetime.now(UTC)
        analysis.price_band = simulated.price_band
        analysis.agent_states = simulated.agent_states
        analysis.region_scores = simulated.region_scores
        analysis.comparison = simulated.comparison
        if simulated.report is not None:
            analysis.report = simulated.report
        analysis.status = "awaiting_approval"
        analysis.approved_at = None
        analysis.approved_region = None
        analysis.approval_note = None
        analysis.rejected_at = None
        analysis.rejection_reason = None

        next_seq = (analysis.trace[-1].seq + 1) if analysis.trace else 1
        applied_event = TraceEvent(
            seq=next_seq,
            kind="decision",
            stage="what_if_applied",
            summary=f"Applied what-if price band {payload.price_band!r} to analysis.",
            details={
                "applied_at": applied_at.isoformat(),
                "price_band": payload.price_band,
                "new_findings_count": response.new_findings_count,
                "recommended_region": response.comparison.recommended_region,
            },
        )
        analysis.trace.append(applied_event)
        save_trace_event(db, analysis.id, applied_event)
        save_analysis(db, analysis, sync_traces=False)
        broker.publish(
            analysis_id,
            "status_changed",
            {
                "id": analysis.id,
                "status": analysis.status,
                "analysis": analysis.model_dump(mode="json"),
            },
            db=db,
        )
        response.saved = True

    return response


@router.post(
    "/{analysis_id}/share",
    response_model=ShareLinkResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_analysis_share_link(
    analysis_id: str,
    payload: CreateShareLinkRequest = Body(default_factory=CreateShareLinkRequest),
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> ShareLinkResponse:
    """Create a tokenized, expiring read-only public snapshot link for an analysis."""
    analysis = load_owned_analysis(db, analysis_id, current_user)
    if analysis.report is None and not analysis.region_scores:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only analyses with results or a generated report can be shared.",
        )
    return create_share_link(
        db,
        analysis=analysis,
        owner_id=current_user.id,
        expires_in_hours=payload.expires_in_hours,
    )


@router.get("/{analysis_id}/shares", response_model=list[ShareLinkListItem])
def list_analysis_share_links(
    analysis_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> list[ShareLinkListItem]:
    """List active (non-expired) share links created for an owned analysis."""
    load_owned_analysis(db, analysis_id, current_user)
    return list_share_links(db, analysis_id=analysis_id, owner_id=current_user.id)


@router.delete("/{analysis_id}/shares/{share_id}")
def delete_analysis_share_link(
    analysis_id: str,
    share_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> dict[str, str]:
    """Revoke an existing share link for an owned analysis."""
    load_owned_analysis(db, analysis_id, current_user)
    revoked = revoke_share_link(
        db,
        analysis_id=analysis_id,
        share_id=share_id,
        owner_id=current_user.id,
    )
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Share link not found.",
        )
    return {"status": "revoked", "id": share_id}


@router.patch("/{analysis_id}/weights", response_model=Analysis)
def update_analysis_weights(
    analysis_id: str,
    payload: UpdateScoringWeightsRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> Analysis:
    """Recompute deterministic weighted scores and rankings with custom weights."""
    analysis = load_owned_analysis(db, analysis_id, current_user)
    if not analysis.region_scores:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only analyses with calculated region scores can be re-weighted.",
        )

    try:
        normalized = payload.weights.as_normalized_dict()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    analysis.scoring_weights = payload.weights
    analysis.region_scores = {
        region: reweight_region_score(score, normalized)
        for region, score in analysis.region_scores.items()
    }
    analysis.comparison = compare_regions(analysis)
    save_analysis(db, analysis, sync_traces=False)
    return analysis


@router.get("/{analysis_id}/feedback", response_model=AnalysisFeedbackResponse)
def read_analysis_feedback(
    analysis_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> AnalysisFeedbackResponse:
    """Return saved report thumbs vote and per-claim disputes for an owned analysis."""
    load_owned_analysis(db, analysis_id, current_user)
    return get_analysis_feedback(db, owner_id=current_user.id, analysis_id=analysis_id)


@router.put("/{analysis_id}/feedback", response_model=AnalysisFeedbackResponse)
def save_analysis_feedback(
    analysis_id: str,
    payload: ReportFeedbackRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> AnalysisFeedbackResponse:
    """Persist or clear report thumbs up/down feedback feeding into quality metrics."""
    load_owned_analysis(db, analysis_id, current_user)
    return upsert_report_vote(
        db,
        owner_id=current_user.id,
        analysis_id=analysis_id,
        vote=payload.vote,
        note=payload.note,
    )


@router.put("/{analysis_id}/claims/dispute", response_model=AnalysisFeedbackResponse)
def save_claim_dispute(
    analysis_id: str,
    payload: ClaimDisputeRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> AnalysisFeedbackResponse:
    """Flag or clear a per-claim inaccuracy / staleness dispute for quality metrics."""
    load_owned_analysis(db, analysis_id, current_user)
    return upsert_claim_dispute(
        db,
        owner_id=current_user.id,
        analysis_id=analysis_id,
        finding_id=payload.finding_id,
        reason=payload.reason,
        note=payload.note,
    )


@router.get("/{analysis_id}/comments", response_model=list[AnalysisComment])
def read_analysis_comments(
    analysis_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> list[AnalysisComment]:
    """List approval-gate comments for an owned or team-shared analysis."""
    load_accessible_analysis(db, analysis_id, current_user)
    return list_analysis_comments(db, analysis_id)


@router.post(
    "/{analysis_id}/comments",
    response_model=AnalysisComment,
    status_code=status.HTTP_201_CREATED,
)
def post_analysis_comment(
    analysis_id: str,
    payload: CreateCommentRequest,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> AnalysisComment:
    """Post a discussion comment at the analysis approval gate."""
    _analysis, role = load_accessible_analysis(db, analysis_id, current_user)
    comment = add_analysis_comment(
        db,
        analysis_id=analysis_id,
        author=current_user,
        author_role=role,
        body=payload.body,
    )
    comment_ws_manager.publish_from_sync(
        analysis_id,
        {
            "type": "comment_created",
            "comment": comment.model_dump(mode="json"),
        },
    )
    return comment


@router.delete("/{analysis_id}/comments/{comment_id}")
def remove_analysis_comment(
    analysis_id: str,
    comment_id: str,
    current_user: UserPublic = Depends(get_current_user),
    db: Database = Depends(get_database),
) -> dict[str, str]:
    """Delete an approval-gate comment (author or analysis owner only)."""
    analysis, _role = load_accessible_analysis(db, analysis_id, current_user)
    try:
        deleted = delete_analysis_comment(
            db,
            analysis_id=analysis_id,
            comment_id=comment_id,
            actor_id=current_user.id,
            analysis_owner_id=analysis.owner_id,
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Comment not found.",
        )
    comment_ws_manager.publish_from_sync(
        analysis_id,
        {
            "type": "comment_deleted",
            "comment_id": comment_id,
        },
    )
    return {"status": "deleted", "id": comment_id}


@ws_router.websocket("/{analysis_id}/comments/ws")
async def websocket_analysis_comments(
    websocket: WebSocket,
    analysis_id: str,
) -> None:
    """Real-time WebSocket room for approval-gate comments, typing, and presence."""
    db = getattr(websocket.app.state, "database", None)
    if db is None:
        db = get_default_database()

    raw_token = (websocket.cookies.get(SESSION_COOKIE_NAME) or "").strip()
    current_user = get_user_for_token(db, raw_token) if raw_token else None
    if current_user is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    try:
        analysis, role = load_accessible_analysis(db, analysis_id, current_user)
    except HTTPException:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    online = await comment_ws_manager.connect(analysis_id, websocket)
    await websocket.send_json(
        {
            "type": "connected",
            "online_count": online,
            "user_id": current_user.id,
            "role": role,
        }
    )
    await comment_ws_manager.broadcast(
        analysis_id,
        {"type": "presence", "online_count": online},
        exclude=websocket,
    )

    try:
        while True:
            data = await websocket.receive_json()
            if not isinstance(data, dict):
                continue
            event_type = str(data.get("type", "")).strip()

            if event_type == "ping":
                await websocket.send_json({"type": "pong"})
                continue

            if event_type == "typing":
                await comment_ws_manager.broadcast(
                    analysis_id,
                    {
                        "type": "typing",
                        "user_id": current_user.id,
                        "name": current_user.name,
                    },
                    exclude=websocket,
                )
                continue

            if event_type == "comment":
                try:
                    req = CreateCommentRequest(body=str(data.get("body", "")))
                except ValidationError:
                    await websocket.send_json(
                        {
                            "type": "error",
                            "detail": "Comment must be between 1 and 2,000 characters.",
                        }
                    )
                    continue
                comment = add_analysis_comment(
                    db,
                    analysis_id=analysis_id,
                    author=current_user,
                    author_role=role,
                    body=req.body,
                )
                await comment_ws_manager.broadcast(
                    analysis_id,
                    {
                        "type": "comment_created",
                        "comment": comment.model_dump(mode="json"),
                    },
                )
                continue

            if event_type == "delete":
                comment_id = str(data.get("comment_id", "")).strip()
                if not comment_id:
                    continue
                try:
                    deleted = delete_analysis_comment(
                        db,
                        analysis_id=analysis_id,
                        comment_id=comment_id,
                        actor_id=current_user.id,
                        analysis_owner_id=analysis.owner_id,
                    )
                except PermissionError as exc:
                    await websocket.send_json({"type": "error", "detail": str(exc)})
                    continue
                if deleted:
                    await comment_ws_manager.broadcast(
                        analysis_id,
                        {"type": "comment_deleted", "comment_id": comment_id},
                    )
                continue
    except WebSocketDisconnect:
        pass
    finally:
        remaining = comment_ws_manager.disconnect(analysis_id, websocket)
        if remaining > 0:
            await comment_ws_manager.broadcast(
                analysis_id,
                {"type": "presence", "online_count": remaining},
            )
