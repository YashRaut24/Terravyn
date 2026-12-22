import { useRef, useState } from "react";

import { useAuth } from "../context/AuthContext";
import { Link } from "../router/Router";
import "./LandingPage.css";

const PREVIEW_TABS = [
  { id: "scores", label: "Score Comparison" },
  { id: "report", label: "Grounded Report" },
  { id: "trace", label: "Live Trace" },
];

const SAMPLE_REGIONS = [
  {
    rank: 1,
    region: "Western Europe",
    overall: 84.2,
    demand: 88,
    competitors: 76,
    regulations: 84,
    distribution: 88,
    recommended: true,
  },
  {
    rank: 2,
    region: "North America",
    overall: 77.6,
    demand: 82,
    competitors: 68,
    regulations: 78,
    distribution: 82,
    recommended: false,
  },
  {
    rank: 3,
    region: "Southeast Asia",
    overall: 66.4,
    demand: 74,
    competitors: 64,
    regulations: 56,
    distribution: 68,
    recommended: false,
  },
];

const SAMPLE_TRACE = [
  {
    seq: 1,
    kind: "plan",
    stage: "research_plan",
    summary: "Planned 4 topic questions across 3 regions (12 checks total).",
  },
  {
    seq: 4,
    kind: "action",
    stage: "tool_call",
    summary: 'web_search("Western Europe reusable bottle DTC demand 2026")',
  },
  {
    seq: 5,
    kind: "observation",
    stage: "tool_result",
    summary: "Captured 3 sources inside <untrusted_evidence> fence; 1 gap resolved.",
  },
  {
    seq: 9,
    kind: "decision",
    stage: "region_scored",
    summary: "Scored Western Europe: 84.20 / 100 (citations verified).",
  },
];

export function LandingPage() {
  const { user } = useAuth();
  const [previewTab, setPreviewTab] = useState("scores");
  const previewSectionRef = useRef(null);

  function scrollToPreview() {
    previewSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  return (
    <div className="landing-page">
      <section className="card landing-hero" aria-label="Product overview">
        <div className="landing-hero-copy">
          <span className="eyebrow">Multi-Region Market Entry</span>
          <h1 className="landing-hero-title">
            Compare global markets with evidence-backed research.
          </h1>
          <p className="muted-text landing-hero-subtitle">
            Terravyn coordinates AI research across demand, competitors, regulations,
            and distribution—linking every recommendation to recorded citations,
            tracking unresolved gaps, and pausing for human approval.
          </p>

          <div className="landing-hero-actions">
            {user ? (
              <Link to="/dashboard" className="btn-primary">
                Go to Dashboard
              </Link>
            ) : (
              <>
                <Link to="/signup" className="btn-primary">
                  Get Started Free
                </Link>
                <Link to="/login" className="btn-secondary">
                  Log In
                </Link>
              </>
            )}
            <Link to="/demo" className="btn-secondary">
              Try Read-Only Demo
            </Link>
            <button type="button" className="btn-secondary" onClick={scrollToPreview}>
              Explore Sample Output
            </button>
          </div>
        </div>

        <div className="landing-feature-card">
          <ul className="landing-features">
            <li>
              <strong>Grounded reports &amp; citations</strong>
              <span>
                Every claim links to a recorded finding ID with bounded confidence.
              </span>
            </li>
            <li>
              <strong>Live agent trace &amp; guardrails</strong>
              <span>
                Stream plans, retries, and stop rules live with prompt-injection
                fencing.
              </span>
            </li>
            <li>
              <strong>Private RAG, custom weights &amp; teams</strong>
              <span>
                Upload internal PDFs/CSVs, adjust scoring weights, and review with
                role-based approval gates.
              </span>
            </li>
          </ul>
        </div>
      </section>

      <section
        className="card landing-preview"
        aria-label="Sample output preview"
        ref={previewSectionRef}
      >
        <div className="landing-preview-header">
          <div>
            <div className="landing-preview-title-row">
              <h2>Sample Output Preview</h2>
              <span className="badge">Illustrative demo</span>
            </div>
            <p className="muted-text">
              Example run: <strong>Insulated smart water bottle</strong> · mid-range ·
              urban commuters
            </p>
          </div>

          <div className="chip-row" role="tablist" aria-label="Sample preview views">
            {PREVIEW_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={previewTab === tab.id}
                className={`chip ${previewTab === tab.id ? "chip--selected" : ""}`}
                onClick={() => setPreviewTab(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {previewTab === "scores" && (
          <div className="score-table-wrap">
            <table className="score-table">
              <thead>
                <tr>
                  <th>Region</th>
                  <th>Overall</th>
                  <th>Demand (35%)</th>
                  <th>Competitors (25%)</th>
                  <th>Regulations (20%)</th>
                  <th>Distribution (20%)</th>
                </tr>
              </thead>
              <tbody>
                {SAMPLE_REGIONS.map((row) => (
                  <tr key={row.region}>
                    <td>
                      <div className="score-col-head">
                        <span className="score-rank">#{row.rank}</span>
                        <span className="score-region-name">{row.region}</span>
                        {row.recommended && (
                          <span className="leader-badge">Recommended</span>
                        )}
                      </div>
                    </td>
                    <td>
                      <div className="score-overall-cell">
                        <strong>{row.overall.toFixed(1)} / 100</strong>
                        <div className="score-bar" aria-hidden="true">
                          <div
                            className="score-bar-fill"
                            style={{ width: `${row.overall}%` }}
                          />
                        </div>
                      </div>
                    </td>
                    <td>{row.demand}</td>
                    <td>{row.competitors}</td>
                    <td>{row.regulations}</td>
                    <td>{row.distribution}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {previewTab === "report" && (
          <div className="report-body">
            <div className="report-summary-box">
              <h3>Executive Summary</h3>
              <p>
                Western Europe leads overall (84.2 / 100) driven by strong demand and
                mature DTC fulfillment channels, with clear GDPR compliance checkpoints
                for optional app telemetry.
              </p>
            </div>
            <ul className="report-claim-list">
              <li className="report-claim-item">
                <div className="report-claim-main">
                  <p className="report-claim-statement">
                    Mid-range insulated drinkware shows sustained urban commuter
                    adoption across EU capitals.
                  </p>
                  <span className="confidence-pill confidence-pill--high">
                    high confidence
                  </span>
                </div>
                <div className="report-claim-source">
                  <span className="trace-meta-tag">demand</span>
                  <span className="source-text">Cited finding: f-eu-demand-01</span>
                </div>
              </li>
              <li className="report-claim-item">
                <div className="report-claim-main">
                  <p className="report-claim-statement">
                    Country-level radio certification timelines remain an open gap in
                    Southeast Asia.
                  </p>
                  <span className="confidence-pill confidence-pill--medium">
                    medium confidence
                  </span>
                </div>
                <div className="report-claim-source">
                  <span className="trace-meta-tag">regulations</span>
                  <span className="source-text">Open gap tracked for follow-up</span>
                </div>
              </li>
            </ul>
          </div>
        )}

        {previewTab === "trace" && (
          <ol className="trace-timeline">
            {SAMPLE_TRACE.map((event) => (
              <li key={event.seq} className="trace-item">
                <div className="trace-item-top">
                  <div className="trace-item-badges">
                    <span className="trace-seq">#{event.seq}</span>
                    <span className={`trace-kind trace-kind--${event.kind}`}>
                      {event.kind}
                    </span>
                    <span className="trace-stage">{event.stage}</span>
                  </div>
                </div>
                <p className="trace-summary">{event.summary}</p>
              </li>
            ))}
          </ol>
        )}

        <div className="landing-preview-footer">
          <Link to="/demo" className="btn-secondary">
            Open Full Interactive Sandbox →
          </Link>
        </div>
      </section>

      <section className="card landing-workflow" aria-label="How Terravyn works">
        <div className="landing-steps">
          <div className="landing-step-card">
            <span className="landing-step-num">1</span>
            <h3>Define Product &amp; Regions</h3>
            <p className="muted-text">
              Start from scratch or a guided starter template with up to 5 regions and
              private PDF/CSV evidence.
            </p>
          </div>
          <div className="landing-step-card">
            <span className="landing-step-num">2</span>
            <h3>Inspect Live Trace &amp; Scores</h3>
            <p className="muted-text">
              Follow tool calls, retries, and weighted citations streaming over SSE in
              real time.
            </p>
          </div>
          <div className="landing-step-card">
            <span className="landing-step-num">3</span>
            <h3>Simulate, Approve or Rerun</h3>
            <p className="muted-text">
              Test alternate price bands, compare runs side by side, and approve with
              team RBAC workflows.
            </p>
          </div>
        </div>
      </section>

      {!user && (
        <section className="card landing-cta-band" aria-label="Get started">
          <div>
            <h2>Ready to run your first regional analysis?</h2>
            <p className="muted-text">
              Create a free account or inspect the pre-seeded interactive sandbox.
            </p>
          </div>
          <div className="page-header-actions">
            <Link to="/signup" className="btn-primary">
              Create Free Account
            </Link>
            <Link to="/demo" className="btn-secondary">
              Explore Sandbox
            </Link>
          </div>
        </section>
      )}
    </div>
  );
}

export default LandingPage;
