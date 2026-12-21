import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { NotFoundPage } from "./NotFoundPage";

describe("NotFoundPage", () => {
  it("displays the unknown path and navigates back when clicked", async () => {
    const user = userEvent.setup();
    const onGoHome = vi.fn();

    render(<NotFoundPage pathname="/missing/page" onGoHome={onGoHome} authenticated />);

    expect(screen.getByText("404")).toBeInTheDocument();
    expect(screen.getByText("Page not found")).toBeInTheDocument();
    expect(screen.getByText("/missing/page")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Back to Workspace" }));
    expect(onGoHome).toHaveBeenCalledTimes(1);
  });

  it("shows Back to Sign In when unauthenticated", () => {
    render(
      <NotFoundPage pathname="/unknown" onGoHome={vi.fn()} authenticated={false} />
    );
    expect(screen.getByRole("button", { name: "Back to Sign In" })).toBeInTheDocument();
  });
});
