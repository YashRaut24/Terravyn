import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { LandingPage } from "./LandingPage";

describe("LandingPage", () => {
  it("renders product pitch, embedded AuthForm, and interactive sample output tabs", async () => {
    const user = userEvent.setup();

    render(<LandingPage onAuthenticated={vi.fn()} />);

    expect(
      screen.getByText("Compare global markets with evidence-backed research.")
    ).toBeInTheDocument();
    expect(screen.getByText("Illustrative demo")).toBeInTheDocument();
    expect(screen.getByText("Sign In to Terravyn")).toBeInTheDocument();
    expect(screen.getByText("Western Europe")).toBeInTheDocument();
    expect(screen.getByText("84.2 / 100")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Grounded Report" }));
    expect(screen.getByText("Executive Summary")).toBeInTheDocument();
    expect(screen.getByText(/f-eu-demand-01/i)).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Live Trace" }));
    expect(screen.getByText(/<untrusted_evidence> fence/i)).toBeInTheDocument();
  });
});
