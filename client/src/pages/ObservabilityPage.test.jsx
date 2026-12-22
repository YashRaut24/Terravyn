import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { ObservabilityPage } from "./ObservabilityPage";

describe("ObservabilityPage", () => {
  it("loads and displays aggregated usage telemetry", async () => {
    vi.spyOn(api, "getObservability").mockResolvedValueOnce({
      total_analyses: 10,
      completed_analyses: 8,
      failed_analyses: 2,
      total_llm_calls: 42,
      total_prompt_tokens: 12000,
      total_completion_tokens: 3400,
      total_tokens: 15400,
      total_estimated_cost_usd: 0.1234,
      avg_duration_ms: 4250,
      avg_llm_latency_ms: 680,
      total_search_cache_hits: 19,
      feedback_thumbs_up: 6,
      feedback_thumbs_down: 2,
      disputed_claims_count: 3,
      disputed_inaccurate_count: 2,
      disputed_stale_count: 1,
    });

    render(<ObservabilityPage />);

    expect(screen.getByText("Loading usage metrics...")).toBeInTheDocument();

    await waitFor(() =>
      expect(screen.getByText("Usage & Observability")).toBeInTheDocument()
    );
    expect(screen.getByText("8 / 2")).toBeInTheDocument();
    expect(screen.getByText("80%")).toBeInTheDocument();
    expect(screen.getByText("$0.1234")).toBeInTheDocument();
    expect(screen.getByText("15,400")).toBeInTheDocument();
    expect(screen.getByText("4.25 s")).toBeInTheDocument();
    expect(screen.getByText("680 ms")).toBeInTheDocument();
    expect(screen.getByText("19")).toBeInTheDocument();
    expect(screen.getByText("Run Outcomes")).toBeInTheDocument();
    expect(screen.getByText("Token Mix")).toBeInTheDocument();
    expect(screen.getByText(/Completed: 8 \(80%\)/)).toBeInTheDocument();
    expect(screen.getByText(/Failed: 2 \(20%\)/)).toBeInTheDocument();
    expect(screen.getByText(/Prompt: 12,000 \(78%\)/)).toBeInTheDocument();
    expect(screen.getByText(/Completion: 3,400 \(22%\)/)).toBeInTheDocument();
    expect(screen.getByText(/\$0\.0123 avg \/ run/)).toBeInTheDocument();
    expect(screen.getByText(/1,540 avg \/ run/)).toBeInTheDocument();
    expect(screen.getByText("Report Quality Feedback")).toBeInTheDocument();
    expect(screen.getByText("75%")).toBeInTheDocument();
    expect(screen.getByText(/2 inaccurate · 1 stale/)).toBeInTheDocument();
  });

  it("shows empty state when no runs exist and handles error retry", async () => {
    const user = userEvent.setup();
    vi.spyOn(api, "getObservability")
      .mockRejectedValueOnce(new Error("Metrics down"))
      .mockResolvedValueOnce({
        total_analyses: 0,
        completed_analyses: 0,
        failed_analyses: 0,
        total_llm_calls: 0,
        total_prompt_tokens: 0,
        total_completion_tokens: 0,
        total_tokens: 0,
        total_estimated_cost_usd: 0,
        avg_duration_ms: 0,
        avg_llm_latency_ms: 0,
        total_search_cache_hits: 0,
      });

    render(<ObservabilityPage />);

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("Metrics down")
    );

    await user.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() =>
      expect(screen.getByText(/No completed runs yet/i)).toBeInTheDocument()
    );
  });
});
