import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../../api/client";
import { NotificationsPanel } from "./NotificationsPanel";

describe("NotificationsPanel", () => {
  it("loads, saves preferences, and triggers test notifications", async () => {
    const user = userEvent.setup();
    const onNotify = vi.fn();

    vi.spyOn(api, "getNotificationPreferences").mockResolvedValueOnce({
      email_on_complete: false,
      email_on_failure: false,
      webhook_url: "",
      has_webhook_secret: false,
      webhook_events: ["awaiting_approval", "failed"],
    });
    const saveSpy = vi
      .spyOn(api, "updateNotificationPreferences")
      .mockResolvedValueOnce({
        email_on_complete: true,
        email_on_failure: false,
        webhook_url: "https://hooks.example.com/terravyn",
        has_webhook_secret: true,
        webhook_events: ["awaiting_approval", "failed"],
      });
    vi.spyOn(api, "sendTestNotification").mockResolvedValueOnce({
      email_sent: true,
      webhook_sent: true,
      errors: [],
    });

    render(<NotificationsPanel onNotify={onNotify} />);

    await waitFor(() =>
      expect(screen.getByLabelText(/Webhook URL/i)).toBeInTheDocument()
    );

    await user.click(
      screen.getByLabelText(/Email me when analysis is ready for approval/i)
    );
    await user.type(
      screen.getByLabelText(/Webhook URL/i),
      "https://hooks.example.com/terravyn"
    );
    await user.type(screen.getByLabelText(/Signing Secret/i), "my-secret");
    await user.click(screen.getByRole("button", { name: "Save Notifications" }));

    await waitFor(() =>
      expect(saveSpy).toHaveBeenCalledWith({
        email_on_complete: true,
        email_on_failure: false,
        webhook_url: "https://hooks.example.com/terravyn",
        webhook_secret: "my-secret",
        clear_webhook_secret: false,
        webhook_events: ["awaiting_approval", "failed"],
      })
    );
    expect(screen.getByText("Notification preferences saved.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Send Test" }));
    await waitFor(() =>
      expect(
        screen.getByText("Test notification delivered (email sent, webhook sent).")
      ).toBeInTheDocument()
    );
  });
});
