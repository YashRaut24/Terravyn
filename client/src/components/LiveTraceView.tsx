import { useEffect, useMemo, useState } from "react";

import { getAnalysis, getAnalysisStreamUrl } from "../api/client";
import type { Analysis, Topic, TraceEvent, TraceKind } from "../types/analysis";

interface LiveTraceViewProps {
  analysis: Analysis;
  onAnalysisUpdate: (updated: Analysis) => void;
}

type StreamState = "idle" | "streaming" | "reconnecting" | "closed" | "error";

interface SseTracePayload {
  seq?: number;
  trace_id?: string;
  kind?: TraceKind;
  stage?: string;
  region?: string | null;
  topic?: Topic | null;
  summary?: string;
  details?: Record<string, unknown>;
  timestamp?: string;
  status?: Analysis["status"];
}

const TRACE_KINDS: TraceKind[] = ["plan", "action", "observation", "decision"];

function mergeTraceEvents(
  existing: TraceEvent[],
  incoming: TraceEvent[]
): TraceEvent[] {
  const bySeq = new Map<number, TraceEvent>();
  for (const item of existing) {
    bySeq.set(item.seq, item);
  }
  for (const item of incoming) {
    bySeq.set(item.seq, item);
  }
  return Array.from(bySeq.values()).sort((a, b) => a.seq - b.seq);
}

function toTraceEvent(payload: SseTracePayload): TraceEvent | null {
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

function formatTime(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function hasDetails(details: Record<string, unknown>): boolean {
  return Object.keys(details).length > 0;
}

export function LiveTraceView({
  analysis,
  onAnalysisUpdate,
}: LiveTraceViewProps) {
  const [events, setEvents] = useState<TraceEvent[]>(analysis.trace);
  const [streamState, setStreamState] = useState<StreamState>("idle");
  const [kindFilter, setKindFilter] = useState<TraceKind | "all">("all");
  const [regionFilter, setRegionFilter] = useState<string>("all");
  const [streamError, setStreamError] = useState<string | null>(null);

  useEffect(() => {
    setEvents(analysis.trace);
    setStreamError(null);
    setKindFilter("all");
    setRegionFilter("all");
  }, [analysis.id]);

  useEffect(() => {
    if (analysis.trace.length > 0) {
      setEvents((prev) => mergeTraceEvents(prev, analysis.trace));
    }
  }, [analysis.trace]);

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

    const streamUrl = getAnalysisStreamUrl(analysis.id);
    const source = new EventSource(streamUrl);

    function handleSnapshot(event: MessageEvent<string>) {
      if (cancelled) return;
      try {
        const snapshot = JSON.parse(event.data) as Analysis;
        setEvents((prev) => mergeTraceEvents(prev, snapshot.trace ?? []));
        onAnalysisUpdate(snapshot);
      } catch {
        // Ignore malformed snapshot frame
      }
    }

    function handleTrace(event: MessageEvent<string>) {
      if (cancelled) return;
      try {
        const payload = JSON.parse(event.data) as SseTracePayload;
        const traceEvent = toTraceEvent(payload);
        if (traceEvent) {
          setEvents((prev) => mergeTraceEvents(prev, [traceEvent]));
        }
        setStreamState("streaming");
      } catch {
        // Ignore malformed trace frame
      }
    }

    function handleStatusChanged(event: MessageEvent<string>) {
      if (cancelled) return;
      try {
        const payload = JSON.parse(event.data) as {
          analysis?: Analysis;
          status?: Analysis["status"];
        };
        if (payload.analysis) {
          setEvents((prev) =>
            mergeTraceEvents(prev, payload.analysis?.trace ?? [])
          );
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
        if (!cancelled) {
          setEvents((prev) => mergeTraceEvents(prev, latest.trace));
          onAnalysisUpdate(latest);
        }
      } catch {
        // Keep currently streamed events if final refresh fails
      }
    }

    function handleStreamError(event: Event) {
      if (cancelled || finished) return;
      if (event instanceof MessageEvent && typeof event.data === "string") {
        try {
          const payload = JSON.parse(event.data) as { error?: string };
          if (payload.error) {
            setStreamError(payload.error);
            setStreamState("error");
            finished = true;
            source.close();
            void getAnalysis(analysis.id)
              .then((latest) => {
                if (!cancelled) {
                  setEvents((prev) => mergeTraceEvents(prev, latest.trace));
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
    const counts: Record<TraceKind, number> = {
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
        <span className={`stream-pill stream-pill--${streamState}`}>
          {streamBadgeLabel}
        </span>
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
        <p className="muted-text trace-empty">
          {isActiveRun
            ? "Waiting for live plan, action, observation, and decision events..."
            : "No trace events match the current filter."}
        </p>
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
