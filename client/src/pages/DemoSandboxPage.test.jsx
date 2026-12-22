import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { DemoSandboxPage } from "./DemoSandboxPage";

describe("DemoSandboxPage", () => {
  it("renders pre-seeded ScoreTable, ReportView, and LiveTraceView and switches presets", async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();
    const onSignUp = vi.fn();
    const onNotify = vi.fn();

    render(<DemoSandboxPage onBack={onBack} onSignUp={onSignUp} onNotify={onNotify} />);

    expect(screen.getByText("Read-Only Guest Sandbox")).toBeInTheDocument();
    expect(screen.getByText("84.20 / 100")).toBeInTheDocument();
    expect(
      screen.getByText("Live Research Trace — Insulated smart water bottle")
    ).toBeInTheDocument();
    expect(screen.getByText("Trace complete")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Cold-Chain IoT Sensor/i }));
    expect(screen.getByText("81.65 / 100")).toBeInTheDocument();
    expect(
      screen.getByText("Live Research Trace — B2B cold-chain telemetry sensor")
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Back to Home" }));
    expect(onBack).toHaveBeenCalledTimes(1);

    await user.click(
      screen.getByRole("button", { name: "Sign Up to Run Live Research" })
    );
    expect(onSignUp).toHaveBeenCalledTimes(1);
  });
});
