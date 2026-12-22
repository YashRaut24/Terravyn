import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { AuthProvider } from "../context/AuthContext";
import { RouterProvider } from "../router/Router";
import { LandingPage } from "./LandingPage";

describe("LandingPage", () => {
  it("renders product pitch, navigation CTAs, and interactive sample output tabs", async () => {
    const user = userEvent.setup();
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockRejectedValue({ response: { status: 401 } });

    render(
      <AuthProvider>
        <RouterProvider>
          <LandingPage />
        </RouterProvider>
      </AuthProvider>
    );

    expect(
      screen.getByText("Compare global markets with evidence-backed research.")
    ).toBeInTheDocument();
    expect(screen.getByText("Illustrative demo")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Get Started Free" })).toHaveAttribute(
      "href",
      "/signup"
    );
    expect(screen.getByRole("link", { name: "Log In" })).toHaveAttribute(
      "href",
      "/login"
    );
    expect(screen.getByRole("link", { name: "Try Read-Only Demo" })).toHaveAttribute(
      "href",
      "/demo"
    );
    expect(screen.getByText("Western Europe")).toBeInTheDocument();
    expect(screen.getByText("84.2 / 100")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Grounded Report" }));
    expect(screen.getByText("Executive Summary")).toBeInTheDocument();
    expect(screen.getByText(/f-eu-demand-01/i)).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Live Trace" }));
    expect(screen.getByText(/<untrusted_evidence> fence/i)).toBeInTheDocument();
  });
});
