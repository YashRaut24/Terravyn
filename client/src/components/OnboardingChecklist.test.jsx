import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { OnboardingChecklist } from "./OnboardingChecklist";

describe("OnboardingChecklist", () => {
  it("renders first-run steps, applies starter templates, and allows dismissing", async () => {
    const user = userEvent.setup();
    const onUseTemplate = vi.fn();
    const onDismiss = vi.fn();

    render(<OnboardingChecklist onUseTemplate={onUseTemplate} onDismiss={onDismiss} />);

    expect(
      screen.getByText("Launch your first market-entry analysis")
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Smart Water Bottle/i }));
    expect(onUseTemplate).toHaveBeenCalledWith(
      expect.objectContaining({
        product: "Insulated smart water bottle",
        price_band: "mid-range",
      })
    );

    await user.click(screen.getByRole("button", { name: "Hide guide" }));
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });
});
