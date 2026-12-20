import { useEffect, useMemo, useRef, useState } from "react";

import { getAnalysis, getAnalysisStreamUrl } from "../api/client";
import { getErrorMessage } from "../utils/errors";

const TRACE_KINDS = ["plan", "action", "observation", "decision"];
const TOPIC_WEIGHTS = {
  demand: 0.35,
  competitors: 0.25,
  regulations: 0.2,
  distribution: 0.2,
};

function buildOptimisticRegionScore(traceEvent) {
  const details = traceEvent?.details ?? {};
  const region = traceEvent?.region;
  if (!region || typeof details.overall_score !== "number") {
    return null;
  }

  const rawTopics = details.topic_scores ?? {};
  const topicScores = {};
  for (const [topic, weight] of Object.entries(TOPIC_WEIGHTS)) {
    const scoreValue =
      typeof rawTopics[topic] === "number" ? rawTopics[topic] : 0;
    topicScores[topic] = {
      topic,
      score: scoreValue,
      weight,
      weighted_score: Number((scoreValue * weight).toFixed(2)),
      rationale: "Hydrated live while remaining regions finish research.",
      finding_ids: [],
    };
  }

  return {
    region,
    overall_score: details.overall_score,
    summary: traceEvent.summary || `Scored ${region}.`,
    topic_scores: topicScores,
    cited_finding_ids: Array.isArray(details.cited_finding_ids)
      ? details.cited_finding_ids
      : [],
    open_gaps: [],
  };
}

function mergeTraceEvents(existing, incoming) {
  const bySeq = new Map();
  for (const item of existing) {
    bySeq.set(item.seq, item);
  }
  for (const item of incoming) {
    bySeq.set(item.seq, item);
  }
  return Array.from(bySeq.values()).sort((a, b) => a.seq - b.seq);
}

function toTraceEvent(payload) {
  if (
    typeof payload.seq !== "number" ||
    !payload.kind ||
    !payload.stage ||
    typeof payload.summary !== "string"
  ) {
    return null;
  }
  return {
    id: payload.trace_id ?? `seq-${payload.seq}`,
    seq: payload.seq,
    kind: payload.kind,
    stage: payload.stage,
    region: payload.region ?? null,
    topic: payload.topic ?? null,
    summary: payload.summary,
    details: payload.details ?? {},
    timestamp: payload.timestamp ?? new Date().toISOString(),
  };
}

function formatTime(iso) {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function hasDetails(details) {
  return Boolean(details) && Object.keys(details).length > 0;
}

export function LiveTraceView({ analysis, onAnalysisUpdate, onTraceEvent }) {
  const [events, setEvents] = useState(analysis.trace ?? []);
  const [streamState, setStreamState] = useState("idle");
  const [kindFilter, setKindFilter] = useState("all");
  const [regionFilter, setRegionFilter] = useState("all");
  const [streamError, setStreamError] = useState(null);
  const [refreshing, setRefreshing] = useState(false);

  const analysisRef = useRef(analysis);
  analysisRef.current = analysis;
  const onTraceEventRef = useRef(onTraceEvent);
  onTraceEventRef.current = onTraceEvent;
  const eventsCacheRef = useRef({
    analysisId: analysis.id,
    events: analysis.trace ?? [],
  });

  if (eventsCacheRef.current.analysisId !== analysis.id) {
    eventsCacheRef.current = {
      analysisId: analysis.id,
      events: analysis.trace ?? [],
    };
  }

  function applyTraceMerge(incoming, targetId = analysisRef.current.id) {
    setEvents((prev) => {
      const base =
        eventsCacheRef.current.analysisId === targetId
          ? eventsCacheRef.current.events
          : prev;
      const merged = mergeTraceEvents(base, incoming);
      eventsCacheRef.current = { analysisId: targetId, events: merged };
      return merged;
    });
  }

  async function handleManualRefresh() {
    setRefreshing(true);
    setStreamError(null);
    try {
      const latest = await getAnalysis(analysis.id);
      applyTraceMerge(latest.trace ?? [], latest.id);
      onAnalysisUpdate(latest);
    } catch (err) {
      setStreamError(getErrorMessage(err, "Failed to refresh trace."));
    } finally {
      setRefreshing(false);
    }
  }

  useEffect(() => {
    const initial = analysis.trace ?? [];
    eventsCacheRef.current = { analysisId: analysis.id, events: initial };
    setEvents(initial);
    setStreamError(null);
    setKindFilter("all");
    setRegionFilter("all");
  }, [analysis.id]);

  useEffect(() => {
    if (analysis.trace && analysis.trace.length > 0) {
      applyTraceMerge(analysis.trace, analysis.id);
    }
  }, [analysis.id, analysis.trace]);

  const isActiveRun =
    analysis.status === "pending" || analysis.status === "running";

  useEffect(() => {
    if (!isActiveRun) {
      setStreamState("closed");
      return;
    }

    let cancelled = false;
    let finished = false;
    setStreamState("streaming");
    setStreamError(null);

    const knownEvents = mergeTraceEvents(
      eventsCacheRef.current.analysisId === analysis.id
        ? eventsCacheRef.current.events
        : [],
      analysisRef.current.trace ?? []
    );
    const afterSeq = knownEvents[knownEvents.length - 1]?.seq ?? 0;
    const streamUrl = getAnalysisStreamUrl(analysis.id, afterSeq);
    const source = new EventSource(streamUrl, { withCredentials: true });

    function handleSnapshot(event) {
      if (cancelled) return;
      try {
        const snapshot = JSON.parse(event.data);
        applyTraceMerge(snapshot.trace ?? [], analysis.id);
        onAnalysisUpdate(snapshot);
      } catch {
        // Ignore malformed snapshot frame
      }
    }

    function handleTrace(event) {
      if (cancelled) return;
      try {
        const payload = JSON.parse(event.data);
        const traceEvent = toTraceEvent(payload);
        if (traceEvent) {
          applyTraceMerge([traceEvent], analysis.id);
          onTraceEventRef.current?.(analysis.id, traceEvent);

          if (
            traceEvent.stage === "region_scored" ||
            traceEvent.stage === "comparison_completed"
          ) {
            const current = analysisRef.current;
            const optimisticScore = buildOptimisticRegionScore(traceEvent);
            if (optimisticScore) {
              const existingState =
                current.agent_states?.[traceEvent.region] ?? {
                  region: traceEvent.region,
                  status: traceEvent.details?.status ?? "completed",
                  findings: [],
                  open_gaps: [],
                };
              const nextTrace = mergeTraceEvents(
                current.trace ?? [],
                [traceEvent]
              );
              onAnalysisUpdate({
                ...current,
                agent_states: {
                  ...(current.agent_states ?? {}),
                  [traceEvent.region]: {
                    ...existingState,
                    status: traceEvent.details?.status ?? existingState.status,
                  },
                },
                region_scores: {
                  ...(current.region_scores ?? {}),
                  [traceEvent.region]: optimisticScore,
                },
                trace: nextTrace,
              });
            }

            void getAnalysis(analysis.id)
              .then((latest) => {
                if (!cancelled && !finished && latest && typeof latest === "object") {
                  applyTraceMerge(latest.trace ?? [], analysis.id);
                  onAnalysisUpdate(latest);
                }
              })
              .catch(() => {
                // Keep optimistic score/trace hydration when mid-run refresh fails
              });
          }
        }
        setStreamState("streaming");
      } catch {
        // Ignore malformed trace frame
      }
    }

    function handleStatusChanged(event) {
      if (cancelled) return;
      try {
        const payload = JSON.parse(event.data);
        if (payload.analysis) {
          applyTraceMerge(payload.analysis.trace ?? [], analysis.id);
          onAnalysisUpdate(payload.analysis);
        }
      } catch {
        // Ignore malformed status frame
      }
    }

    async function handleDone() {
      finished = true;
      source.close();
      if (cancelled) return;
      setStreamState("closed");
      try {
        const latest = await getAnalysis(analysis.id);
        if (!cancelled && latest && typeof latest === "object") {
          applyTraceMerge(latest.trace ?? [], analysis.id);
          onAnalysisUpdate(latest);
        }
      } catch {
        // Keep currently streamed events if final refresh fails
      }
    }

    function handleStreamError(event) {
      if (cancelled || finished) return;
      if (typeof event.data === "string") {
        try {
          const payload = JSON.parse(event.data);
          if (payload.error) {
            const displayError = payload.error_code
              ? `[${payload.error_code}] ${payload.error}`
              : payload.error;
            setStreamError(displayError);
            setStreamState("error");
            finished = true;
            source.close();
            void getAnalysis(analysis.id)
              .then((latest) => {
                if (!cancelled && latest && typeof latest === "object") {
                  applyTraceMerge(latest.trace ?? [], analysis.id);
                  onAnalysisUpdate(latest);
                }
              })
              .catch(() => {});
            return;
          }
        } catch {
          // Non-JSON transport error falls through to reconnecting state
        }
      }
      setStreamState("reconnecting");
    }

    source.addEventListener("snapshot", handleSnapshot);
    for (const kind of TRACE_KINDS) {
      source.addEventListener(kind, handleTrace);
    }
    source.addEventListener("status_changed", handleStatusChanged);
    source.addEventListener("done", () => {
      void handleDone();
    });
    source.addEventListener("error", handleStreamError);

    return () => {
      cancelled = true;
      source.close();
    };
  }, [analysis.id, isActiveRun, onAnalysisUpdate]);

  const countsByKind = useMemo(() => {
    const counts = {
      plan: 0,
      action: 0,
      observation: 0,
      decision: 0,
    };
    for (const item of events) {
      counts[item.kind] += 1;
    }
    return counts;
  }, [events]);

  const filteredEvents = useMemo(() => {
    return events.filter((item) => {
      if (kindFilter !== "all" && item.kind !== kindFilter) {
        return false;
      }
      if (regionFilter !== "all" && item.region !== regionFilter) {
        return false;
      }
      return true;
    });
  }, [events, kindFilter, regionFilter]);

  const streamBadgeLabel =
    streamState === "streaming"
      ? "Live streaming"
      : streamState === "reconnecting"
        ? "Reconnecting..."
        : streamState === "error"
          ? "Stream error"
          : "Trace complete";

  return (
    <section className="card trace-panel" aria-label="Live research trace">
      <div className="trace-header">
        <div>
          <h2>Live Research Trace — {analysis.product}</h2>
          <p className="muted-text">
            Status: <strong>{analysis.status}</strong> · {events.length}{" "}
            {events.length === 1 ? "event" : "events"}
          </p>
        </div>
        <div className="trace-header-actions">
          <span className={`stream-pill stream-pill--${streamState}`}>
            {streamBadgeLabel}
          </span>
          {(streamState === "reconnecting" || streamState === "error") && (
            <button
              type="button"
              className="btn-secondary btn-sm"
              onClick={() => void handleManualRefresh()}
              disabled={refreshing}
            >
              {refreshing ? "Syncing..." : "Sync Trace"}
            </button>
          )}
        </div>
      </div>

      {streamError && (
        <p className="form-error" role="alert">
          {streamError}
        </p>
      )}

      <div className="trace-controls">
        <div className="chip-row" role="group" aria-label="Filter by trace kind">
          <button
            type="button"
            className={`chip ${kindFilter === "all" ? "chip--selected" : ""}`}
            onClick={() => setKindFilter("all")}
          >
            All ({events.length})
          </button>
          {TRACE_KINDS.map((kind) => (
            <button
              key={kind}
              type="button"
              className={`chip ${kindFilter === kind ? "chip--selected" : ""}`}
              onClick={() => setKindFilter(kind)}
            >
              {kind} ({countsByKind[kind]})
            </button>
          ))}
        </div>

        {analysis.regions.length > 1 && (
          <label className="region-filter">
            <span className="muted-text">Region:</span>
            <select
              value={regionFilter}
              onChange={(e) => setRegionFilter(e.target.value)}
            >
              <option value="all">All regions</option>
              {analysis.regions.map((region) => (
                <option key={region} value={region}>
                  {region}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {filteredEvents.length === 0 ? (
        isActiveRun && events.length === 0 ? (
          <div className="state-banner state-banner--loading" role="status">
            <span className="spinner" aria-hidden="true" />
            <span>
              Waiting for live plan, action, observation, and decision events...
            </span>
          </div>
        ) : events.length === 0 ? (
          <p className="empty-state">
            No trace events were recorded for this analysis.
          </p>
        ) : (
          <div className="empty-state-row">
            <p className="empty-state">
              No trace events match the current filter.
            </p>
            <button
              type="button"
              className="btn-secondary btn-sm"
              onClick={() => {
                setKindFilter("all");
                setRegionFilter("all");
              }}
            >
              Clear Filters
            </button>
          </div>
        )
      ) : (
        <ol className="trace-timeline">
          {filteredEvents.map((item) => (
            <li key={`${item.seq}-${item.id}`} className="trace-item">
              <div className="trace-item-top">
                <div className="trace-item-badges">
                  <span className="trace-seq">#{item.seq}</span>
                  <span className={`trace-kind trace-kind--${item.kind}`}>
                    {item.kind}
                  </span>
                  <span className="trace-stage">{item.stage}</span>
                  {item.region && (
                    <span className="trace-meta-tag">{item.region}</span>
                  )}
                  {item.topic && (
                    <span className="trace-meta-tag">{item.topic}</span>
                  )}
                </div>
                <time className="trace-time" dateTime={item.timestamp}>
                  {formatTime(item.timestamp)}
                </time>
              </div>
              <p className="trace-summary">{item.summary}</p>
              {hasDetails(item.details) && (
                <details className="trace-details">
                  <summary>Details</summary>
                  <pre>{JSON.stringify(item.details, null, 2)}</pre>
                </details>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
