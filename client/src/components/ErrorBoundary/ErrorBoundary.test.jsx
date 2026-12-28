import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ErrorBoundary } from "./ErrorBoundary";

function Boom({ shouldThrow }) {
  if (shouldThrow) {
    throw new Error("Rendered crash");
  }
  return <p>Healthy view</p>;
}

describe("ErrorBoundary", () => {
  it("renders a 500 fallback screen on render errors and recovers via Try Again", async () => {
    const user = userEvent.setup();
    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const onReset = vi.fn();

    const { rerender } = render(
      <ErrorBoundary onReset={onReset}>
        <Boom shouldThrow />
      </ErrorBoundary>
    );

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByText("500")).toBeInTheDocument();
    expect(screen.getByText("Something went wrong")).toBeInTheDocument();
    expect(screen.getByText("Rendered crash")).toBeInTheDocument();

    rerender(
      <ErrorBoundary onReset={onReset}>
        <Boom shouldThrow={false} />
      </ErrorBoundary>
    );

    await user.click(screen.getByRole("button", { name: "Try Again" }));
    expect(onReset).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Healthy view")).toBeInTheDocument();

    consoleSpy.mockRestore();
  });
});
