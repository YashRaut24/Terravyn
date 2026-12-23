import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { AuthProvider } from "../context/AuthContext";
import { RouterProvider } from "../router/Router";
import { LandingPage } from "./LandingPage";

describe("LandingPage", () => {
  it("renders plain-language overview, 5-step workflow flowchart, scoring pillars, and auth CTAs", () => {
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
    expect(screen.getByRole("link", { name: "Get Started Free" })).toHaveAttribute(
      "href",
      "/signup"
    );
    expect(screen.getAllByRole("link", { name: "Log In" })[0]).toHaveAttribute(
      "href",
      "/login"
    );
    expect(
      screen.getByText("How to use Terravyn in 5 simple steps")
    ).toBeInTheDocument();
    expect(screen.getByText("Enter your product")).toBeInTheDocument();
    expect(screen.getByText("Add your own files")).toBeInTheDocument();
    expect(screen.getByText("Watch the research live")).toBeInTheDocument();
    expect(screen.getByText("Compare & test prices")).toBeInTheDocument();
    expect(screen.getByText("Review, share & decide")).toBeInTheDocument();
    expect(screen.getByText("Customer Demand")).toBeInTheDocument();
    expect(screen.getByText("Who Terravyn is made for")).toBeInTheDocument();
  });
});
