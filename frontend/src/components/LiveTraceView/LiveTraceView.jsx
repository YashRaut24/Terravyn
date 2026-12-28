import { useEffect, useMemo, useRef, useState } from "react";

import { getAnalysis, getAnalysisStreamUrl } from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import "./LiveTraceView.css";

const TRACE_KINDS = ["plan", "action", "observation", "decision"];

const KIND_LABELS = {
  plan: "Plan",
  action: "Search",
  observation: "Result",
  decision: "Update",
};

const STAGE_LABELS = {
  research_plan: "Planning research",
  question_started: "Checking question",
  question_completed: "Question answered",
  tool_call: "Searching sources",
  tool_result: "Reading results",
  tool_error: "Search issue",
  finding_recorded: "Evidence saved",
  weak_observation: "Limited info found",
  retry_requested: "Trying again",
  region_started: "Started region",
  region_resumed: "Resumed region",
  region_completed: "Finished region",
  region_scored: "Score calculated",
  comparison_completed: "Regions compared",
  analysis_resumed: "Resumed research",
  stop_rule: "Paused early",
  retry: "Retrying search",
  report_completed: "Report ready",
  analysis_completed: "Analysis finished",
  user_approved: "Approved by user",
  user_rejected: "Rejected by user",
  user_cancelled: "Cancelled by user",
  user_rerun_requested: "Re-run requested",
  what_if_research: "Price test",
  what_if_applied: "Price update saved",
};

const TOPIC_LABELS = {
  demand: "Customer Demand",
  competitors: "Competition",
  regulations: "Rules & Requirements",
  distribution: "Ways to Sell",
};

const TOOL_LABELS = {
  web_search: "Web search",
  fetch_page: "Web page reader",
  search_private_documents: "Your uploaded documents",
  get_region_market_data: "Built-in sample dataset",
};

const TECHNICAL_ERROR_RE =
  /(Database objects do not implement|NotImplementedError|Traceback|KeyError|TypeError|ValueError|AttributeError|pymongo|mongodb)/i;

function friendlyErrorText(raw) {
  const text = String(raw || "").trim();
  if (!text) return "";
  if (TECHNICAL_ERROR_RE.test(text)) {
    return "A temporary technical issue interrupted this search. Please try again.";
  }
  if (/SEARCH_API_KEY/i.test(text)) {
    return "Web search is not set up right now. Add your search key to enable live results.";
  }
  if (/timeout|timed out/i.test(text)) {
    return "The search took too long to respond. Please try again.";
  }
  return text.replace(/^Tool \w+ failed:\s*/i, "");
}

function friendlySummary(item) {
  const raw = String(item?.summary || "").trim();
  if (!raw) return "Progress update recorded.";
  if (TECHNICAL_ERROR_RE.test(raw)) {
    return "A temporary technical issue interrupted this step. Please try again.";
  }
  return raw
    .replace(/^Calling web_search\.?$/i, "Searching the web for fresh sources...")
    .replace(/^Calling fetch_page\.?$/i, "Reading details from a web page...")
    .replace(
      /^Calling search_private_documents\.?$/i,
      "Checking your uploaded documents..."
    )
    .replace(
      /^Calling get_region_market_data\.?$/i,
      "Checking built-in sample market data..."
    )
    .replace(/repeated tool failure/gi, "repeated search issues")
    .replace(/web_search/g, "web search")
    .replace(/fetch_page/g, "web page reader")
    .replace(/search_private_documents/g, "your documents");
}

function friendlyLabel(map, key) {
  if (!key) return "";
  return map[key] || String(key).replaceAll("_", " ");
}

function friendlyReason(reason) {
  const text = String(reason || "").trim();
  if (!text) return "";
  if (/repeated tool failure/i.test(text)) {
    return "Stopped after repeated search issues so you do not have to wait unnecessarily.";
  }
  return friendlyErrorText(text);
}

function safeHttpUrl(url) {
  try {
    const parsed = new URL(String(url || ""));
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.href;
    }
  } catch {
    // Ignore invalid URLs.
  }
  return null;
}

function humanizeKey(key) {
  const custom = {
    question_count: "Questions to check",
    tool_calls: "Searches made",
    finding_count: "Facts found",
    cited_finding_ids: "Sources cited",
    open_gap_count: "Open questions",
    max_results: "Max results",
    cache_hit: "Reused saved result",
    retry_count: "Retry attempts",
    duration_ms: "Time taken",
    region_count: "Regions checked",
    regions: "Regions",
    feedback: "Your feedback",
    approved_region: "Chosen region",
    note: "Note",
    rejection_reason: "Reason",
    price_band: "Price range",
  };
  if (custom[key]) return custom[key];
  return String(key)
    .replaceAll("_", " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function formatSimpleValue(key, value) {
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (key === "duration_ms" && typeof value === "number") {
    return value >= 1000 ? `${(value / 1000).toFixed(1)} s` : `${Math.round(value)} ms`;
  }
  if (key === "cited_finding_ids" && Array.isArray(value)) {
    return `${value.length} ${value.length === 1 ? "source" : "sources"}`;
  }
  if (typeof value === "number") return value.toLocaleString();
  return friendlyErrorText(String(value));
}

function renderFriendlyDetails(details) {
  if (!details || typeof details !== "object") return null;

  const toolName = details.tool || details.result?.tool;
  const query = details.query || details.arguments?.query;
  const rawError = details.error || details.result?.error;
  const score =
    typeof details.overall_score === "number" ? details.overall_score : null;
  const reason = details.reason ? friendlyReason(details.reason) : null;
  const openGaps = Array.isArray(details.open_gaps)
    ? details.open_gaps.map((g) => friendlyErrorText(g)).filter(Boolean)
    : [];
  const resultsList = Array.isArray(details.result?.results)
    ? details.result.results
    : Array.isArray(details.results)
      ? details.results
      : null;
  const topicScores =
    details.topic_scores && typeof details.topic_scores === "object"
      ? Object.entries(details.topic_scores).filter(([, v]) => typeof v === "number")
      : [];
  const statusText = details.region_status || details.status;

  const hasQuestionProgress =
    typeof details.question_index === "number" &&
    typeof details.total_questions === "number" &&
    details.total_questions > 0;
  const currentQ = hasQuestionProgress ? details.question_index + 1 : 0;
  const totalQ = hasQuestionProgress ? details.total_questions : 0;
  const qPct = hasQuestionProgress
    ? Math.min(100, Math.round((currentQ / totalQ) * 100))
    : 0;

  const handledKeys = new Set([
    "tool",
    "query",
    "arguments",
    "result",
    "results",
    "error",
    "overall_score",
    "topic_scores",
    "reason",
    "open_gaps",
    "region_status",
    "status",
    "question_index",
    "total_questions",
    "next_step",
  ]);

  const statCards = [];
  if (toolName) {
    statCards.push({
      label: "Source",
      value: friendlyLabel(TOOL_LABELS, toolName),
    });
  }
  if (score !== null) {
    statCards.push({
      label: "Overall Score",
      value: `${score.toFixed(2)} / 100`,
    });
  }
  if (statusText) {
    statCards.push({
      label: "Status",
      value: String(statusText).replaceAll("_", " "),
    });
  }
  if (resultsList) {
    statCards.push({
      label: "Sources Found",
      value: `${resultsList.length} ${resultsList.length === 1 ? "source" : "sources"}`,
    });
  }

  const extraChips = [];
  const regionPlanCards = [];
  for (const [key, value] of Object.entries(details)) {
    if (handledKeys.has(key) || value === null || value === undefined || value === "") {
      continue;
    }
    if (
      typeof value === "string" ||
      typeof value === "number" ||
      typeof value === "boolean"
    ) {
      statCards.push({
        label: humanizeKey(key),
        value: formatSimpleValue(key, value),
      });
    } else if (Array.isArray(value) && value.length > 0) {
      if (key === "cited_finding_ids") {
        statCards.push({
          label: humanizeKey(key),
          value: formatSimpleValue(key, value),
        });
      } else if (
        key === "regions" &&
        value.every((item) => item && typeof item === "object" && item.region)
      ) {
        for (const entry of value) {
          regionPlanCards.push(entry);
        }
      } else if (value.every((item) => typeof item === "string")) {
        extraChips.push({ label: humanizeKey(key), items: value });
      }
    }
  }

  const hasAnyContent =
    hasQuestionProgress ||
    statCards.length > 0 ||
    Boolean(query) ||
    Boolean(reason) ||
    topicScores.length > 0 ||
    Boolean(rawError) ||
    Boolean(resultsList && resultsList.length > 0) ||
    regionPlanCards.length > 0 ||
    extraChips.length > 0 ||
    openGaps.length > 0;

  if (!hasAnyContent) return null;

  return (
    <div className="trace-friendly-details">
      {hasQuestionProgress && (
        <div className="trace-progress-wrap">
          <div className="trace-progress-head">
            <span>
              Question {currentQ} of {totalQ}
            </span>
            <span>{qPct}%</span>
          </div>
          <div className="trace-progress-bar" aria-hidden="true">
            <div className="trace-progress-fill" style={{ width: `${qPct}%` }} />
          </div>
        </div>
      )}

      {statCards.length > 0 && (
        <div className="trace-stat-grid">
          {statCards.map((card) => (
            <div key={card.label} className="trace-stat-card">
              <span className="trace-stat-label">{card.label}</span>
              <strong className="trace-stat-value">{card.value}</strong>
            </div>
          ))}
        </div>
      )}

      {query && (
        <div className="trace-detail-row">
          <span className="trace-detail-label">Searched for:</span>
          <span className="trace-detail-value">&ldquo;{query}&rdquo;</span>
        </div>
      )}

      {reason && (
        <div className="trace-detail-row">
          <span className="trace-detail-label">Why:</span>
          <span className="trace-detail-value">{reason}</span>
        </div>
      )}

      {topicScores.length > 0 && (
        <div className="trace-topic-bars">
          {topicScores.map(([topic, value]) => (
            <div key={topic} className="trace-progress-wrap">
              <div className="trace-progress-head">
                <span>{friendlyLabel(TOPIC_LABELS, topic)}</span>
                <span>{value.toFixed(0)} / 100</span>
              </div>
              <div className="trace-progress-bar" aria-hidden="true">
                <div
                  className="trace-progress-fill"
                  style={{ width: `${Math.max(0, Math.min(100, value))}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      )}

      {rawError && (
        <p className="trace-detail-error" role="status">
          {friendlyErrorText(rawError)}
        </p>
      )}

      {resultsList && resultsList.length > 0 && (
        <div>
          <span className="trace-detail-label">Sources reviewed:</span>
          <ul className="trace-sources-list">
            {resultsList.slice(0, 5).map((source, idx) => {
              const safeUrl = safeHttpUrl(source?.url);
              const title = source?.title || safeUrl || `Source ${idx + 1}`;
              return (
                <li key={idx} className="trace-source-card">
                  {safeUrl ? (
                    <a
                      href={safeUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="trace-source-link"
                    >
                      {title}
                    </a>
                  ) : (
                    <strong>{title}</strong>
                  )}
                  {source?.snippet && (
                    <p className="trace-source-snippet">{source.snippet}</p>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {regionPlanCards.length > 0 && (
        <div className="trace-stat-grid">
          {regionPlanCards.map((entry, idx) => (
            <div key={entry.region || idx} className="trace-stat-card">
              <span className="trace-stat-label">{entry.region}</span>
              <strong className="trace-stat-value">
                {Array.isArray(entry.questions)
                  ? `${entry.questions.length} ${entry.questions.length === 1 ? "question" : "questions"}`
                  : typeof entry.question_count === "number"
                    ? `${entry.question_count} ${entry.question_count === 1 ? "question" : "questions"}`
                    : "Planned"}
              </strong>
            </div>
          ))}
        </div>
      )}

      {extraChips.map((group) => (
        <div key={group.label}>
          <span className="trace-detail-label">{group.label}:</span>
          <div className="trace-chip-list">
            {group.items.map((item, idx) => (
              <span key={idx} className="trace-chip">
                {friendlyErrorText(item)}
              </span>
            ))}
          </div>
        </div>
      ))}

      {openGaps.length > 0 && (
        <div>
          <span className="trace-detail-label">Still missing / needs attention:</span>
          <ul className="trace-detail-gaps">
            {openGaps.map((gap, idx) => (
              <li key={idx}>{gap}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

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
    const scoreValue = typeof rawTopics[topic] === "number" ? rawTopics[topic] : 0;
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

  const isActiveRun = analysis.status === "pending" || analysis.status === "running";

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
              const existingState = current.agent_states?.[traceEvent.region] ?? {
                region: traceEvent.region,
                status: traceEvent.details?.status ?? "completed",
                findings: [],
                open_gaps: [],
              };
              const nextTrace = mergeTraceEvents(current.trace ?? [], [traceEvent]);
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
      ? "Updating live"
      : streamState === "reconnecting"
        ? "Reconnecting..."
        : streamState === "error"
          ? "Connection issue"
          : "Finished";

  return (
    <section className="card trace-panel" aria-label="Research progress">
      <div className="trace-header">
        <div>
          <h2>Research Progress — {analysis.product}</h2>
          <p className="muted-text">
            Status: <strong>{analysis.status.replaceAll("_", " ")}</strong> ·{" "}
            {events.length} {events.length === 1 ? "step" : "steps"}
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
              {refreshing ? "Refreshing..." : "Refresh Progress"}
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
        <div className="chip-row" role="group" aria-label="Filter by step type">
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
              {KIND_LABELS[kind]} ({countsByKind[kind]})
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
            <span>Starting research — progress updates will appear here live...</span>
          </div>
        ) : events.length === 0 ? (
          <p className="empty-state">
            No progress updates were recorded for this analysis.
          </p>
        ) : (
          <div className="empty-state-row">
            <p className="empty-state">No updates match the current filter.</p>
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
                    {friendlyLabel(KIND_LABELS, item.kind)}
                  </span>
                  <span className="trace-stage">
                    {friendlyLabel(STAGE_LABELS, item.stage)}
                  </span>
                  {item.region && <span className="trace-meta-tag">{item.region}</span>}
                  {item.topic && (
                    <span className="trace-meta-tag">
                      {friendlyLabel(TOPIC_LABELS, item.topic)}
                    </span>
                  )}
                </div>
                <time className="trace-time" dateTime={item.timestamp}>
                  {formatTime(item.timestamp)}
                </time>
              </div>
              <p className="trace-summary">{friendlySummary(item)}</p>
              {hasDetails(item.details) &&
                (() => {
                  const content = renderFriendlyDetails(item.details);
                  if (!content) return null;
                  return (
                    <details className="trace-details">
                      <summary>See details</summary>
                      {content}
                    </details>
                  );
                })()}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
