import inspect
import json
import logging
import os
import threading

from pymongo.database import Database
from backend.services.agent import AnalysisCancelledError, run_analysis
from backend.models.documents import private_docs_context
from backend.services.notifications import notify_analysis_event
from backend.services.job_queue import (
    claim_specific_analysis_job,
    make_worker_id,
    process_claimed_job,
)
from backend.models.analyses import (
    get_analysis_status,
    load_analysis,
    save_analysis,
    save_trace_event,
)
from backend.models.schemas import Analysis
from backend.services.error_mapping import sanitize_analysis_error
from backend.services.event_broker import AnalysisEventBroker
from backend.services.web_tools import search_cache_context

logger = logging.getLogger(__name__)


def _parse_max_concurrent() -> int:
    raw = os.getenv("MAX_CONCURRENT_ANALYSES", "4").strip()
    try:
        parsed = int(raw)
    except ValueError:
        return 4
    return max(1, parsed)


_execution_semaphore = threading.BoundedSemaphore(_parse_max_concurrent())


def execute_analysis(
    analysis_id: str,
    db: Database,
    broker: AnalysisEventBroker,
) -> Analysis | None:
    """Run or resume an analysis while persisting checkpoints and publishing progress."""
    with _execution_semaphore:
        analysis = load_analysis(db, analysis_id)
        if analysis is None or analysis.status == "cancelled":
            return analysis

        analysis.status = "running"
        analysis.error = None
        analysis.error_code = None
        save_analysis(db, analysis)
        broker.publish(
            analysis_id,
            "status_changed",
            {"id": analysis.id, "status": analysis.status},
            db=db,
        )

        def is_cancelled() -> bool:
            return get_analysis_status(db, analysis_id) == "cancelled"

        def on_progress(
            event_name: str,
            updated_analysis: Analysis,
            payload: dict[str, object],
        ) -> None:
            if is_cancelled():
                return
            seq = payload.get("seq")
            if isinstance(seq, int) and updated_analysis.trace:
                matching_event = next(
                    (item for item in reversed(updated_analysis.trace) if item.seq == seq),
                    None,
                )
                if matching_event is not None:
                    save_trace_event(db, updated_analysis.id, matching_event)
            save_analysis(db, updated_analysis, sync_traces=False)
            broker.publish(
                analysis_id,
                event_name,
                {
                    "id": updated_analysis.id,
                    "status": updated_analysis.status,
                    **payload,
                },
                db=db,
            )

        try:
            with (
                search_cache_context(db),
                private_docs_context(db, analysis.owner_id or "", analysis.document_ids),
            ):
                side_effect = getattr(run_analysis, "side_effect", None)
                sig_target = side_effect if callable(side_effect) else run_analysis
                accepts_should_cancel = False
                try:
                    sig = inspect.signature(sig_target)
                    accepts_should_cancel = "should_cancel" in sig.parameters or any(
                        param.kind == inspect.Parameter.VAR_KEYWORD
                        for param in sig.parameters.values()
                    )
                except (TypeError, ValueError):
                    accepts_should_cancel = True

                if accepts_should_cancel:
                    run_analysis(
                        analysis,
                        on_progress=on_progress,
                        should_cancel=is_cancelled,
                    )
                else:
                    run_analysis(
                        analysis,
                        on_progress=on_progress,
                    )
            if is_cancelled():
                return load_analysis(db, analysis_id) or analysis
            save_analysis(db, analysis)
            logger.info(
                "Analysis telemetry %s",
                json.dumps(
                    {
                        "analysis_id": analysis.id,
                        "status": analysis.status,
                        "duration_ms": analysis.metrics.total_duration_ms,
                        "llm_calls": analysis.metrics.llm_calls,
                        "total_tokens": analysis.metrics.total_tokens,
                        "estimated_cost_usd": analysis.metrics.estimated_cost_usd,
                        "search_cache_hits": analysis.metrics.search_cache_hits,
                    },
                    sort_keys=True,
                ),
            )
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
            notify_analysis_event(db, analysis)
        except AnalysisCancelledError:
            latest = load_analysis(db, analysis_id)
            return latest or analysis
        except Exception as exc:
            if is_cancelled():
                return load_analysis(db, analysis_id) or analysis
            logger.exception("Analysis %s failed", analysis_id)
            error_code, safe_error = sanitize_analysis_error(exc)
            analysis.status = "failed"
            analysis.error_code = error_code
            analysis.error = safe_error
            save_analysis(db, analysis)
            broker.publish(
                analysis_id,
                "error",
                {
                    "id": analysis.id,
                    "status": "failed",
                    "error_code": error_code,
                    "error": safe_error,
                },
                db=db,
            )
            notify_analysis_event(db, analysis)
        return analysis


def claim_and_execute_analysis(
    analysis_id: str,
    db: Database,
    broker: AnalysisEventBroker,
    worker_id: str | None = None,
) -> None:
    """Atomically claim a newly enqueued job and run it inside embedded mode."""
    resolved_worker_id = worker_id or make_worker_id()
    job = claim_specific_analysis_job(db, analysis_id, resolved_worker_id)
    if job is None:
        return

    def run_job(target_id: str) -> str:
        result = execute_analysis(target_id, db, broker)
        return result.status if result is not None else "failed"

    def notify_max_attempts(target_id: str) -> None:
        broker.publish(
            target_id,
            "error",
            {
                "id": target_id,
                "status": "failed",
                "error_code": "MAX_ATTEMPTS_EXCEEDED",
                "error": "Analysis interrupted too many times and could not be resumed.",
            },
            db=db,
        )

    process_claimed_job(
        db,
        job,
        resolved_worker_id,
        run_job,
        on_max_attempts_exceeded=notify_max_attempts,
    )
