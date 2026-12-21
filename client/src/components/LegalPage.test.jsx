import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { LegalPage } from "./LegalPage";

describe("LegalPage", () => {
  it("renders Terms of Service and Privacy Policy with back navigation", async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();

    const { rerender } = render(<LegalPage doc="terms" onBack={onBack} />);
    expect(screen.getByText("Terms of Service")).toBeInTheDocument();
    expect(screen.getByText(/AI-Generated Content Disclaimer/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Back" }));
    expect(onBack).toHaveBeenCalledTimes(1);

    rerender(<LegalPage doc="privacy" onBack={onBack} />);
    expect(screen.getByText("Privacy Policy")).toBeInTheDocument();
    expect(screen.getByText(/GDPR & Privacy Rights/i)).toBeInTheDocument();
  });
});
