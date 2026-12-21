import { useEffect, useMemo, useState } from "react";

const FEEDBACK_STORAGE_KEY = "terravyn_report_feedback";

function readStoredFeedback(analysisId) {
  if (!analysisId || typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(FEEDBACK_STORAGE_KEY);
    if (!raw) return null;
    const map = JSON.parse(raw);
    const val = map?.[analysisId];
    return val === "up" || val === "down" ? val : null;
  } catch {
    return null;
  }
}

function writeStoredFeedback(analysisId, value) {
  if (!analysisId || typeof window === "undefined") return;
  try {
    const raw = window.localStorage.getItem(FEEDBACK_STORAGE_KEY);
    const map = raw ? JSON.parse(raw) : {};
    if (value) {
      map[analysisId] = value;
    } else {
      delete map[analysisId];
    }
    window.localStorage.setItem(FEEDBACK_STORAGE_KEY, JSON.stringify(map));
  } catch {
    // Ignore storage quota/privacy mode failures.
  }
}

function buildFindingsMap(analysis) {
  const map = new Map();
  const states = analysis.agent_states ?? {};
  for (const state of Object.values(states)) {
    for (const finding of state.findings ?? []) {
      map.set(finding.id, finding);
    }
  }
  return map;
}

function getSafeExternalUrl(rawUrl) {
  if (typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.href;
    }
    return null;
  } catch {
    return null;
  }
}

function formatSourceLabel(url) {
  try {
    const parsed = new URL(url);
    return parsed.hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function formatTimestamp(iso) {
  if (!iso) return "";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString();
}

function ClaimItem({ claim, finding }) {
  const safeUrl = finding ? getSafeExternalUrl(finding.source_url) : null;

  return (
    <li className="report-claim-item">
      <div className="report-claim-main">
        <p className="report-claim-statement">{claim.statement}</p>
        <span className={`confidence-pill confidence-pill--${claim.confidence}`}>
          {claim.confidence} confidence
        </span>
      </div>
      <div className="report-claim-source">
        {finding ? (
          <>
            <span className="trace-meta-tag">{finding.topic}</span>
            {safeUrl ? (
              <a
                href={safeUrl}
                target="_blank"
                rel="noreferrer noopener"
                className="source-link"
                title={safeUrl}
              >
                Source: {formatSourceLabel(safeUrl)} ↗
              </a>
            ) : finding.source_url ? (
              <span className="source-text">Source: Invalid URL omitted</span>
            ) : (
              <span className="source-text">Source: Tool evidence (no URL)</span>
            )}
            <span className="source-evidence" title={finding.evidence}>
              — {finding.evidence}
            </span>
          </>
        ) : (
          <span className="source-text">Finding ID: {claim.finding_id}</span>
        )}
      </div>
    </li>
  );
}

export function ReportView({ analysis, onFeedback = null }) {
  const [viewMode, setViewMode] = useState("structured");
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState(null);
  const [feedback, setFeedback] = useState(() => readStoredFeedback(analysis?.id));

  useEffect(() => {
    setFeedback(readStoredFeedback(analysis?.id));
  }, [analysis?.id]);

  function handleFeedback(vote) {
    const next = feedback === vote ? null : vote;
    setFeedback(next);
    writeStoredFeedback(analysis?.id, next);
    if (typeof onFeedback === "function") {
      onFeedback(next, analysis?.id);
    }
  }

  const findingsById = useMemo(() => buildFindingsMap(analysis), [analysis]);
  const report = analysis.report;

  const citedFindings = useMemo(() => {
    if (!report) return [];
    const seen = new Set();
    const list = [];
    const allClaims = [
      ...(report.key_claims ?? []),
      ...(report.region_plans ?? []).flatMap((plan) => plan.claims ?? []),
    ];
    for (const claim of allClaims) {
      if (seen.has(claim.finding_id)) continue;
      seen.add(claim.finding_id);
      const finding = findingsById.get(claim.finding_id);
      if (finding) {
        list.push(finding);
      }
    }
    return list;
  }, [report, findingsById]);

  if (!report) {
    const isRunning = analysis.status === "pending" || analysis.status === "running";
    const isFailed = analysis.status === "failed";
    return (
      <section className="card" aria-label="Market-entry report">
        <div className="section-header">
          <h2>Market-Entry Report</h2>
        </div>
        {isRunning ? (
          <div className="state-banner state-banner--loading" role="status">
            <span className="spinner" aria-hidden="true" />
            <span>
              Waiting for region scoring and grounding checks to generate the
              market-entry report...
            </span>
          </div>
        ) : isFailed ? (
          <div className="form-error" role="alert">
            {analysis.error || "Analysis failed before generating a report."}
          </div>
        ) : (
          <p className="empty-state">
            No report has been generated for this analysis yet.
          </p>
        )}
      </section>
    );
  }

  async function handleCopyMarkdown() {
    setCopyError(null);
    try {
      await navigator.clipboard.writeText(report.markdown);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
      setCopyError("Clipboard access was blocked by the browser.");
    }
  }

  return (
    <section className="card" aria-label="Market-entry report">
      <div className="report-header">
        <div>
          <h2>Market-Entry Report</h2>
          <p className="muted-text">
            Generated {formatTimestamp(report.generated_at)}
            {report.recommended_region
              ? ` · Recommended: ${report.recommended_region}`
              : ""}
          </p>
        </div>

        <div className="report-actions">
          <div className="chip-row" role="group" aria-label="Report view mode">
            <button
              type="button"
              className={`chip ${viewMode === "structured" ? "chip--selected" : ""}`}
              onClick={() => setViewMode("structured")}
            >
              Structured View
            </button>
            <button
              type="button"
              className={`chip ${viewMode === "markdown" ? "chip--selected" : ""}`}
              onClick={() => setViewMode("markdown")}
            >
              Markdown
            </button>
          </div>
          {viewMode === "markdown" && (
            <button
              type="button"
              className="btn-secondary"
              onClick={handleCopyMarkdown}
            >
              {copied ? "Copied!" : "Copy Markdown"}
            </button>
          )}
        </div>
      </div>

      {copyError && (
        <p className="form-error" role="alert">
          {copyError}
        </p>
      )}

      {viewMode === "markdown" ? (
        <pre className="report-markdown-pre">{report.markdown}</pre>
      ) : (
        <div className="report-body">
          <div className="report-summary-box">
            <h3>Executive Summary</h3>
            <p>{report.executive_summary}</p>
          </div>

          {report.key_claims?.length > 0 && (
            <div className="report-section">
              <h3>Key Evidence-Backed Claims</h3>
              <ul className="report-claim-list">
                {report.key_claims.map((claim, index) => (
                  <ClaimItem
                    key={`${claim.finding_id}-${index}`}
                    claim={claim}
                    finding={findingsById.get(claim.finding_id)}
                  />
                ))}
              </ul>
            </div>
          )}

          <div className="report-section">
            <h3>Regional Entry Plans</h3>
            <div className="region-plan-list">
              {report.region_plans.map((plan) => (
                <article key={plan.region} className="region-plan-card">
                  <div className="region-plan-head">
                    <div>
                      <h4>
                        #{plan.rank} {plan.region}
                      </h4>
                      <span className="muted-text">
                        Score: {plan.overall_score.toFixed(2)} / 100
                      </span>
                    </div>
                    {report.recommended_region === plan.region && (
                      <span className="leader-badge">Recommended</span>
                    )}
                  </div>

                  <p className="region-plan-rec">{plan.recommendation}</p>

                  <div className="region-plan-sub">
                    <h5>Supporting Claims</h5>
                    {plan.claims?.length > 0 ? (
                      <ul className="report-claim-list">
                        {plan.claims.map((claim, index) => (
                          <ClaimItem
                            key={`${plan.region}-${claim.finding_id}-${index}`}
                            claim={claim}
                            finding={findingsById.get(claim.finding_id)}
                          />
                        ))}
                      </ul>
                    ) : (
                      <p className="muted-text">
                        No verified findings recorded for this region.
                      </p>
                    )}
                  </div>

                  {plan.open_gaps?.length > 0 && (
                    <div className="region-plan-sub">
                      <h5>Open Gaps</h5>
                      <ul className="gap-list">
                        {plan.open_gaps.map((gap, index) => (
                          <li key={index}>{gap}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {plan.next_steps?.length > 0 && (
                    <div className="region-plan-sub">
                      <h5>Next Steps</h5>
                      <ul className="next-steps-list">
                        {plan.next_steps.map((step, index) => (
                          <li key={index}>{step}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </article>
              ))}
            </div>
          </div>

          {citedFindings.length > 0 && (
            <div className="report-section">
              <h3>Cited Sources ({citedFindings.length})</h3>
              <ol className="sources-list">
                {citedFindings.map((finding) => {
                  const safeSourceUrl = getSafeExternalUrl(finding.source_url);
                  return (
                    <li key={finding.id} className="source-item">
                      <div className="source-item-top">
                        <div className="trace-item-badges">
                          <span className="trace-meta-tag">{finding.region}</span>
                          <span className="trace-meta-tag">{finding.topic}</span>
                          <span
                            className={`confidence-pill confidence-pill--${finding.confidence}`}
                          >
                            {finding.confidence} confidence
                          </span>
                        </div>
                        {safeSourceUrl ? (
                          <a
                            href={safeSourceUrl}
                            target="_blank"
                            rel="noreferrer noopener"
                            className="source-link"
                          >
                            {safeSourceUrl} ↗
                          </a>
                        ) : finding.source_url ? (
                          <span className="source-text">
                            Invalid or unsupported URL omitted
                          </span>
                        ) : (
                          <span className="source-text">
                            No external URL (tool observation)
                          </span>
                        )}
                      </div>
                      <p className="source-item-claim">{finding.claim}</p>
                      <p className="muted-text">{finding.evidence}</p>
                    </li>
                  );
                })}
              </ol>
            </div>
          )}
        </div>
      )}

      <div className="report-feedback" role="group" aria-label="Report feedback">
        <span className="report-feedback-label">Was this report helpful?</span>
        <div className="report-feedback-actions">
          <button
            type="button"
            className={`feedback-btn ${feedback === "up" ? "feedback-btn--active" : ""}`}
            aria-pressed={feedback === "up"}
            onClick={() => handleFeedback("up")}
          >
            👍 Helpful
          </button>
          <button
            type="button"
            className={`feedback-btn ${feedback === "down" ? "feedback-btn--active" : ""}`}
            aria-pressed={feedback === "down"}
            onClick={() => handleFeedback("down")}
          >
            👎 Needs work
          </button>
        </div>
      </div>
    </section>
  );
}
