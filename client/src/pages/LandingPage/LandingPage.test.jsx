import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import * as api from "../../api/client";
import { AuthProvider } from "../../context/AuthContext";
import { RouterProvider } from "../../router/Router";
import { LandingPage } from "./LandingPage";

describe("LandingPage", () => {
  it("renders overview, quick 5-step strip, capabilities, comparisons, FAQ, and links to How It Works", () => {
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
      screen.getByText(/Know which market to launch in next/i)
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole("link", { name: "Get Started Free" })[0]
    ).toHaveAttribute("href", "/signup");
    expect(screen.getAllByRole("link", { name: "Log In" })[0]).toHaveAttribute(
      "href",
      "/login"
    );
    expect(screen.getByRole("link", { name: "How It Works" })).toHaveAttribute(
      "href",
      "/how-it-works"
    );
    expect(screen.getByText("How Terravyn works in 5 quick steps")).toBeInTheDocument();
    expect(screen.getByText("Live Web Research")).toBeInTheDocument();
    expect(screen.getByText("Custom Priority Sliders")).toBeInTheDocument();
    expect(
      screen.getByText("A better way than guesswork or messy spreadsheets")
    ).toBeInTheDocument();
    expect(screen.getByText("Common questions")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /See Detailed Visual Guide/i })
    ).toHaveAttribute("href", "/how-it-works");
    expect(screen.queryByText(/sample report/i)).not.toBeInTheDocument();
  });
});
