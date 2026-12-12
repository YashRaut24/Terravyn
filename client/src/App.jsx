import { useCallback, useEffect, useState } from "react";

import { checkHealth, listAnalyses } from "./api/client";
import { AnalysisForm } from "./components/AnalysisForm";
import { LiveTraceView } from "./components/LiveTraceView";
import { ReportView } from "./components/ReportView";
import { ScoreTable } from "./components/ScoreTable";

export function App() {
  const [connection, setConnection] = useState("checking");
  const [analyses, setAnalyses] = useState([]);
  const [selectedId, setSelectedId] = useState(null);

  useEffect(() => {
    let active = true;

    async function loadInitialState() {
      try {
        await checkHealth();
        if (!active) return;
        setConnection("connected");
        const recent = await listAnalyses({ limit: 10 });
        if (!active) return;
        setAnalyses(recent);
        if (recent.length > 0) {
          setSelectedId(recent[0].id);
        }
      } catch {
        if (!active) return;
        setConnection("disconnected");
      }
    }

    loadInitialState();
    return () => {
      active = false;
    };
  }, []);

  const handleCreated = useCallback((analysis) => {
    setAnalyses((prev) => [
      analysis,
      ...prev.filter((item) => item.id !== analysis.id),
    ]);
    setSelectedId(analysis.id);
    setConnection("connected");
  }, []);

  const handleAnalysisUpdate = useCallback((updated) => {
    setAnalyses((prev) => {
      const exists = prev.some((item) => item.id === updated.id);
      if (!exists) {
        return [updated, ...prev];
      }
      return prev.map((item) => (item.id === updated.id ? updated : item));
    });
  }, []);

  const selectedAnalysis =
    analyses.find((item) => item.id === selectedId) ?? null;

  const pillClass =
    connection === "connected"
      ? "status-pill status-pill--ok"
      : connection === "disconnected"
        ? "status-pill status-pill--error"
        : "status-pill";

  return (
    <main className="app-shell">
      <header className="app-header">
        <div>
          <h1 className="app-title">Terravyn</h1>
          <p className="app-subtitle">
            Evidence-backed market-entry research across target regions.
          </p>
        </div>
        <span className={pillClass}>
          {connection === "connected"
            ? "API connected"
            : connection === "disconnected"
              ? "API offline"
              : "Connecting..."}
        </span>
      </header>

      <AnalysisForm onCreated={handleCreated} />

      {selectedAnalysis && (
        <>
          <ScoreTable analysis={selectedAnalysis} />
          <ReportView analysis={selectedAnalysis} />
          <LiveTraceView
            analysis={selectedAnalysis}
            onAnalysisUpdate={handleAnalysisUpdate}
          />
        </>
      )}

      <section className="card">
        <h2>Recent Analyses</h2>
        {analyses.length === 0 ? (
          <p className="muted-text">No analyses recorded yet.</p>
        ) : (
          <ul className="analysis-list">
            {analyses.map((item) => (
              <li
                key={item.id}
                className={`analysis-list-item ${
                  item.id === selectedId ? "analysis-list-item--active" : ""
                }`}
              >
                <button
                  type="button"
                  className="analysis-list-button"
                  onClick={() => setSelectedId(item.id)}
                >
                  <div>
                    <strong>{item.product}</strong>
                    <span className="analysis-meta">
                      {item.price_band} · {item.target_customer} ·{" "}
                      {item.regions.join(", ")}
                    </span>
                  </div>
                  <span className={`badge badge--${item.status}`}>
                    {item.status}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  );
}

export default App;
