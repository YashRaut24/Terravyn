import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import * as api from "../../api/client";
import { AuthProvider } from "../../context/AuthContext";
import { RouterProvider } from "../../router/Router";
import { HowItWorksPage } from "./HowItWorksPage";

describe("HowItWorksPage", () => {
  it("renders end-to-end visual flow, 6 detailed steps, scoring bar, and team roles with zero demo data", () => {
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockRejectedValue({ response: { status: 401 } });

    render(
      <AuthProvider>
        <RouterProvider>
          <HowItWorksPage />
        </RouterProvider>
      </AuthProvider>
    );

    expect(
      screen.getByText("How Terravyn works — what it does and how to use it")
    ).toBeInTheDocument();
    expect(screen.getByText("End-to-End Flow Diagram")).toBeInTheDocument();
    expect(screen.getByText("Create your account & workspace")).toBeInTheDocument();
    expect(screen.getByText("Review, share & make the final call")).toBeInTheDocument();
    expect(
      screen.getByText("How every region gets its 0–100 score")
    ).toBeInTheDocument();
    expect(screen.getByText("Team Roles & Permissions")).toBeInTheDocument();
    expect(screen.queryByText(/Smart Water Bottle/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Cold-Chain IoT Sensor/i)).not.toBeInTheDocument();
  });
});
