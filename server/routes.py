"""Backward-compatible re-export shim for server.api.analyses and server.services."""

from server.api.analyses import (
    approve_analysis,
    cancel_analysis,
    create_analysis,
    delete_analysis,
    get_analysis,
    get_analysis_traces,
    get_observability,
    list_analyses,
    reject_analysis,
    rerun_analysis,
    router,
    stream_analysis,
    what_if_pricing,
)
from server.api.dependencies import get_event_broker
from server.api.dependencies import load_owned_analysis as _load_owned_analysis
from server.repositories.analyses import (
    load_analysis,
    save_analysis,
    save_trace_event,
)
from server.services.analysis_runner import (
    claim_and_execute_analysis,
    execute_analysis,
)
from server.services.error_mapping import (
    sanitize_analysis_error as _sanitize_analysis_error,
)
from server.services.event_broker import (
    AnalysisEventBroker,
    format_sse,
)
from server.services.event_broker import parse_last_event_seq as _parse_last_event_seq
from server.services.event_broker import trace_sse_payload as _trace_sse_payload
from server.services.lifecycle import (
    TERMINAL_RUN_STATUSES,
    apply_approval,
    apply_rejection,
)
from server.services.lifecycle import atomic_transition_analysis as _atomic_transition_analysis

__all__ = [
    "AnalysisEventBroker",
    "TERMINAL_RUN_STATUSES",
    "apply_approval",
    "apply_rejection",
    "approve_analysis",
    "cancel_analysis",
    "claim_and_execute_analysis",
    "create_analysis",
    "delete_analysis",
    "execute_analysis",
    "format_sse",
    "get_analysis",
    "get_analysis_traces",
    "get_event_broker",
    "get_observability",
    "list_analyses",
    "load_analysis",
    "reject_analysis",
    "rerun_analysis",
    "router",
    "save_analysis",
    "save_trace_event",
    "stream_analysis",
    "what_if_pricing",
]
