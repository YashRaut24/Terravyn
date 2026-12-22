import { useState } from "react";

import { LiveTraceView } from "../components/LiveTraceView";
import { ReportView } from "../components/ReportView";
import { ScoreTable } from "../components/ScoreTable";
import { DEMO_PRESETS } from "../data/demoPresets";
import "./DemoSandboxPage.css";

export function DemoSandboxPage({ onBack, onSignUp, onNotify = null }) {
  const [selectedId, setSelectedId] = useState(DEMO_PRESETS[0].id);

  const selectedPreset =
    DEMO_PRESETS.find((item) => item.id === selectedId) ?? DEMO_PRESETS[0];
  const analysis = selectedPreset.analysis;

  function handleFeedback(vote) {
    if (!onNotify) return;
    if (vote === "up") {
      onNotify("Saved locally for this demo report.", "success");
    } else if (vote === "down") {
      onNotify("Feedback saved locally for this demo report.", "info");
    }
  }

  return (
    <div className="demo-sandbox">
      <section className="card demo-banner" aria-label="Guest demo sandbox">
        <div className="demo-banner-top">
          <div>
            <div className="demo-banner-title-row">
              <span className="eyebrow">Read-Only Guest Sandbox</span>
              <span className="badge">No account required</span>
            </div>
            <h2>Explore a complete Terravyn market-entry analysis</h2>
            <p className="muted-text">
              These pre-seeded presets run entirely in your browser with sample data—no
              API calls or signup required. Create a free account to run live web
              research on your own product.
            </p>
          </div>
          <div className="demo-banner-actions">
            {onBack && (
              <button type="button" className="btn-secondary" onClick={onBack}>
                Back to Home
              </button>
            )}
            {onSignUp && (
              <button type="button" className="btn-primary" onClick={onSignUp}>
                Sign Up to Run Live Research
              </button>
            )}
          </div>
        </div>

        <div
          className="demo-preset-grid"
          role="group"
          aria-label="Choose a sample preset"
        >
          {DEMO_PRESETS.map((preset) => {
            const active = preset.id === selectedPreset.id;
            return (
              <button
                key={preset.id}
                type="button"
                aria-pressed={active}
                className={`demo-preset-card ${active ? "demo-preset-card--active" : ""}`}
                onClick={() => setSelectedId(preset.id)}
              >
                <strong>{preset.label}</strong>
                <span className="muted-text">{preset.tagline}</span>
                <span className="demo-preset-cta">
                  {active ? "Viewing report" : "View sample →"}
                </span>
              </button>
            );
          })}
        </div>
      </section>

      <ScoreTable analysis={analysis} />
      <ReportView analysis={analysis} readOnly onFeedback={handleFeedback} />
      <LiveTraceView
        analysis={analysis}
        onAnalysisUpdate={() => {}}
        onTraceEvent={() => {}}
      />
    </div>
  );
}

export default DemoSandboxPage;
