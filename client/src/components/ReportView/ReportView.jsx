import { useEffect, useMemo, useState } from "react";

import {
  createShareLink,
  getAnalysisFeedback,
  listShareLinks,
  revokeShareLink,
  submitClaimDispute,
  submitReportFeedback,
} from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import "./ReportView.css";
import {
  downloadReportCsv,
  downloadReportHtml,
  printReportAsPdf,
} from "../../utils/reportExport";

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

function ClaimItem({
  claim,
  finding,
  dispute = null,
  canDispute = false,
  onDispute = null,
}) {
  const safeUrl = finding ? getSafeExternalUrl(finding.source_url) : null;

  return (
    <li className={`report-claim-item ${dispute ? "report-claim-item--disputed" : ""}`}>
      <div className="report-claim-main">
        <p className="report-claim-statement">{claim.statement}</p>
        <div className="report-claim-pills">
          {dispute && <span className="dispute-pill">Flagged: {dispute.reason}</span>}
          <span className={`confidence-pill confidence-pill--${claim.confidence}`}>
            {claim.confidence} confidence
          </span>
        </div>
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
      {canDispute && claim.finding_id && (
        <div
          className="claim-dispute-actions"
          role="group"
          aria-label="Claim quality feedback"
        >
          <button
            type="button"
            className={`dispute-btn ${dispute?.reason === "inaccurate" ? "dispute-btn--active" : ""}`}
            aria-pressed={dispute?.reason === "inaccurate"}
            onClick={() =>
              onDispute?.(
                claim.finding_id,
                dispute?.reason === "inaccurate" ? "clear" : "inaccurate"
              )
            }
          >
            Mark inaccurate
          </button>
          <button
            type="button"
            className={`dispute-btn ${dispute?.reason === "stale" ? "dispute-btn--active" : ""}`}
            aria-pressed={dispute?.reason === "stale"}
            onClick={() =>
              onDispute?.(
                claim.finding_id,
                dispute?.reason === "stale" ? "clear" : "stale"
              )
            }
          >
            Mark stale
          </button>
        </div>
      )}
    </li>
  );
}

export function ReportView({
  analysis,
  onFeedback = null,
  onNotify = null,
  readOnly = false,
  canShare = false,
  persistFeedback = false,
}) {
  const [viewMode, setViewMode] = useState("structured");
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState(null);
  const [shareOpen, setShareOpen] = useState(false);
  const [shareTtl, setShareTtl] = useState(168);
  const [shareLoading, setShareLoading] = useState(false);
  const [shareError, setShareError] = useState(null);
  const [latestShareUrl, setLatestShareUrl] = useState(null);
  const [activeShares, setActiveShares] = useState([]);
  const [feedback, setFeedback] = useState(() => readStoredFeedback(analysis?.id));
  const [claimDisputes, setClaimDisputes] = useState({});

  useEffect(() => {
    setFeedback(readStoredFeedback(analysis?.id));
    setClaimDisputes({});
    setShareOpen(false);
    setLatestShareUrl(null);
    setActiveShares([]);
    setShareError(null);

    if (!persistFeedback || readOnly || !analysis?.id) return;
    let cancelled = false;
    void getAnalysisFeedback(analysis.id)
      .then((data) => {
        if (cancelled || !data) return;
        setFeedback(data.report_vote ?? null);
        setClaimDisputes(data.claim_disputes ?? {});
      })
      .catch(() => {
        // Keep local fallback state silently if feedback fetch fails.
      });
    return () => {
      cancelled = true;
    };
  }, [analysis?.id, persistFeedback, readOnly]);

  async function handleToggleShare() {
    const nextOpen = !shareOpen;
    setShareOpen(nextOpen);
    if (!nextOpen || !canShare || readOnly) return;
    setShareError(null);
    try {
      const items = await listShareLinks(analysis.id);
      setActiveShares(Array.isArray(items) ? items : []);
    } catch (err) {
      setShareError(getErrorMessage(err, "Unable to load active share links."));
    }
  }

  async function handleCreateShare() {
    setShareLoading(true);
    setShareError(null);
    try {
      const created = await createShareLink(analysis.id, shareTtl);
      setLatestShareUrl(created.share_url);
      setActiveShares((prev) => [
        {
          id: created.id,
          analysis_id: created.analysis_id,
          expires_at: created.expires_at,
          created_at: created.created_at,
        },
        ...prev,
      ]);
      onNotify?.("Shareable read-only link created.", "success");
    } catch (err) {
      setShareError(getErrorMessage(err, "Failed to create share link."));
    } finally {
      setShareLoading(false);
    }
  }

  async function handleRevokeShare(shareId) {
    setShareError(null);
    try {
      await revokeShareLink(analysis.id, shareId);
      setActiveShares((prev) => prev.filter((item) => item.id !== shareId));
      onNotify?.("Share link revoked.", "info");
    } catch (err) {
      setShareError(getErrorMessage(err, "Failed to revoke share link."));
    }
  }

  async function handleCopyShareUrl() {
    if (!latestShareUrl) return;
    try {
      await navigator.clipboard.writeText(latestShareUrl);
      onNotify?.("Share link copied to clipboard.", "success");
    } catch {
      setShareError("Could not copy link automatically. Select and copy it below.");
    }
  }

  function handleExportPdf() {
    const opened = printReportAsPdf(analysis);
    if (!opened) {
      setCopyError("Popup blocked. Allow popups or download the HTML report to print.");
    } else {
      setCopyError(null);
    }
  }

  function handleFeedback(vote) {
    const next = feedback === vote ? null : vote;
    setFeedback(next);
    writeStoredFeedback(analysis?.id, next);
    if (persistFeedback && !readOnly && analysis?.id) {
      void submitReportFeedback(analysis.id, next ?? "clear")
        .then((res) => {
          if (res) {
            setFeedback(res.report_vote ?? null);
            setClaimDisputes(res.claim_disputes ?? {});
          }
        })
        .catch(() => {
          // Local vote already saved; ignore transient sync error.
        });
    }
    if (typeof onFeedback === "function") {
      onFeedback(next, analysis?.id);
    }
  }

  async function handleClaimDispute(findingId, reason) {
    if (!persistFeedback || readOnly || !analysis?.id) return;
    try {
      const res = await submitClaimDispute(analysis.id, findingId, reason);
      setClaimDisputes(res?.claim_disputes ?? {});
      if (reason === "clear") {
        onNotify?.("Claim flag cleared.", "info");
      } else {
        onNotify?.(`Marked claim as ${reason} for quality metrics.`, "info");
      }
    } catch (err) {
      onNotify?.(
        getErrorMessage(err, "Unable to save claim feedback right now."),
        "error"
      );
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
              className="btn-secondary btn-sm"
              onClick={handleCopyMarkdown}
            >
              {copied ? "Copied!" : "Copy Markdown"}
            </button>
          )}
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={() => downloadReportCsv(analysis)}
          >
            Export CSV
          </button>
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={() => downloadReportHtml(analysis)}
          >
            Export HTML
          </button>
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={handleExportPdf}
          >
            Export PDF
          </button>
          {canShare && !readOnly && (
            <button
              type="button"
              className="btn-primary btn-sm"
              aria-expanded={shareOpen}
              onClick={() => void handleToggleShare()}
            >
              {shareOpen ? "Close Share" : "Share Link"}
            </button>
          )}
        </div>
      </div>

      {shareOpen && canShare && !readOnly && (
        <div className="share-panel" aria-label="Share report snapshot">
          <div className="share-panel-row">
            <label htmlFor="share-ttl-select">Link expires in</label>
            <select
              id="share-ttl-select"
              value={shareTtl}
              onChange={(event) => setShareTtl(Number(event.target.value))}
              disabled={shareLoading}
            >
              <option value={24}>24 hours</option>
              <option value={168}>7 days</option>
              <option value={720}>30 days</option>
            </select>
            <button
              type="button"
              className="btn-primary btn-sm"
              onClick={() => void handleCreateShare()}
              disabled={shareLoading}
            >
              {shareLoading ? "Creating..." : "Create Share Link"}
            </button>
          </div>

          {latestShareUrl && (
            <div className="share-url-box">
              <input
                type="text"
                readOnly
                aria-label="Shareable snapshot URL"
                value={latestShareUrl}
              />
              <button
                type="button"
                className="btn-secondary btn-sm"
                onClick={() => void handleCopyShareUrl()}
              >
                Copy Link
              </button>
            </div>
          )}

          {shareError && (
            <p className="form-error" role="alert">
              {shareError}
            </p>
          )}

          {activeShares.length > 0 && (
            <ul className="share-list">
              {activeShares.map((item) => (
                <li key={item.id} className="share-list-item">
                  <span className="muted-text">
                    Expires {formatTimestamp(item.expires_at)}
                  </span>
                  <button
                    type="button"
                    className="btn-danger btn-sm"
                    onClick={() => void handleRevokeShare(item.id)}
                  >
                    Revoke
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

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
                    dispute={claimDisputes[claim.finding_id] ?? null}
                    canDispute={persistFeedback && !readOnly}
                    onDispute={(fid, reason) => void handleClaimDispute(fid, reason)}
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
                            dispute={claimDisputes[claim.finding_id] ?? null}
                            canDispute={persistFeedback && !readOnly}
                            onDispute={(fid, reason) =>
                              void handleClaimDispute(fid, reason)
                            }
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
