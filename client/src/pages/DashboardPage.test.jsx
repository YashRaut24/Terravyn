import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { Navbar } from "../components/Navbar";
import { ToastContainer } from "../components/ToastContainer";
import { AuthProvider } from "../context/AuthContext";
import { ThemeProvider } from "../context/ThemeContext";
import { RouterProvider } from "../router/Router";
import { makeAnalysis, makeUser } from "../test/fixtures";
import { DashboardPage } from "./DashboardPage";

describe("DashboardPage, Navbar mobile menu, and ToastContainer", () => {
  it("renders KPIs, recent analyses links, and triggers template navigation on empty state", async () => {
    const user = userEvent.setup();
    const onUseTemplate = vi.fn();
    const onDismiss = vi.fn();
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());

    render(
      <ThemeProvider>
        <AuthProvider>
          <RouterProvider>
            <Navbar totalAnalysesCount={0} />
            <DashboardPage
              analyses={[]}
              totalCount={0}
              onUseTemplate={onUseTemplate}
              onDismissOnboarding={onDismiss}
            />
          </RouterProvider>
        </AuthProvider>
      </ThemeProvider>
    );

    expect(
      screen.getByText("Launch your first market-entry analysis")
    ).toBeInTheDocument();

    // Toggle mobile menu drawer
    await user.click(screen.getByRole("button", { name: "Toggle navigation menu" }));
    expect(
      screen.getByRole("navigation", { name: "Mobile navigation" })
    ).toBeInTheDocument();

    // Click onboarding starter template -> routes to /new
    await user.click(screen.getByRole("button", { name: /Smart Water Bottle/i }));
    expect(onUseTemplate).toHaveBeenCalledTimes(1);
    expect(window.location.pathname).toBe("/new");
  });

  it("renders recent analyses list with links to /analyses/:id", () => {
    const item = makeAnalysis({
      id: "dash-1",
      product: "Solar Kit",
      status: "approved",
    });
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());

    render(
      <AuthProvider>
        <RouterProvider>
          <DashboardPage analyses={[item]} totalCount={1} />
        </RouterProvider>
      </AuthProvider>
    );

    expect(screen.getByText("Solar Kit")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Solar Kit/i })).toHaveAttribute(
      "href",
      "/analyses/dash-1"
    );
  });

  it("renders and dismisses ToastContainer notifications", async () => {
    const user = userEvent.setup();
    const onDismiss = vi.fn();

    render(
      <ToastContainer
        toasts={[{ id: 1, message: "Saved successfully", variant: "success" }]}
        onDismiss={onDismiss}
      />
    );

    expect(screen.getByText("Saved successfully")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Dismiss notification" }));
    expect(onDismiss).toHaveBeenCalledWith(1);
  });
});
