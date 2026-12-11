import { useEffect, useState } from "react";

import { checkHealth, listAnalyses } from "./api/client";
import type { Analysis } from "./types/analysis";

type ConnectionState = "checking" | "connected" | "disconnected";

export function App() {
  const [connection, setConnection] = useState<ConnectionState>("checking");
  const [analyses, setAnalyses] = useState<Analysis[]>([]);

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

      <section className="card">
        <h2>Recent Analyses</h2>
        {analyses.length === 0 ? (
          <p>No analyses recorded yet.</p>
        ) : (
          <ul>
            {analyses.map((item) => (
              <li key={item.id}>
                <strong>{item.product}</strong> — {item.regions.join(", ")} ({item.status})
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  );
}

export default App;
