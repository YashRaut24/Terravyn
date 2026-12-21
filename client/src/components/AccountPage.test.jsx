import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { makeUser } from "../test/fixtures";
import { AccountPage } from "./AccountPage";

describe("AccountPage", () => {
  it("handles email verification request/confirmation, GDPR export, and account deletion", async () => {
    const user = userEvent.setup();
    const accountUser = makeUser({ email_verified: false });
    const onUserUpdated = vi.fn();
    const onAccountDeleted = vi.fn();
    const onNotify = vi.fn();

    vi.spyOn(api, "requestEmailVerification").mockResolvedValueOnce({
      status: "verification_sent",
      message: "Verification instructions sent.",
      dev_token: "verify-tok-1234567890",
    });
    vi.spyOn(api, "verifyEmailToken").mockResolvedValueOnce({
      ...accountUser,
      email_verified: true,
    });
    vi.spyOn(api, "exportUserData").mockResolvedValueOnce({
      exported_at: "2026-12-21T00:00:00Z",
      user: accountUser,
      analyses: [],
      traces: [],
    });
    vi.spyOn(api, "deleteUserAccount").mockResolvedValueOnce({
      status: "account_deleted",
      message: "Deleted.",
    });

    const createObjectUrlSpy = vi.fn().mockReturnValue("blob:mock-export");
    const revokeObjectUrlSpy = vi.fn();
    Object.defineProperty(URL, "createObjectURL", {
      value: createObjectUrlSpy,
      configurable: true,
      writable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      value: revokeObjectUrlSpy,
      configurable: true,
      writable: true,
    });

    render(
      <AccountPage
        user={accountUser}
        onUserUpdated={onUserUpdated}
        onAccountDeleted={onAccountDeleted}
        onNotify={onNotify}
      />
    );

    expect(screen.getByText("Unverified")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Send Verification Email" }));
    await waitFor(() =>
      expect(screen.getByText(/verify-tok-1234567890/)).toBeInTheDocument()
    );

    await user.type(
      screen.getByLabelText("Verification Token"),
      "verify-tok-1234567890"
    );
    await user.click(screen.getByRole("button", { name: "Verify Email" }));
    await waitFor(() =>
      expect(onUserUpdated).toHaveBeenCalledWith({
        ...accountUser,
        email_verified: true,
      })
    );

    await user.click(screen.getByRole("button", { name: "Download My Data (JSON)" }));
    await waitFor(() => expect(createObjectUrlSpy).toHaveBeenCalledTimes(1));
    expect(revokeObjectUrlSpy).toHaveBeenCalledWith("blob:mock-export");

    await user.click(screen.getByRole("button", { name: "Delete Account" }));
    await user.type(
      screen.getByLabelText("Confirm Current Password"),
      "SecretPass123!"
    );
    await user.click(
      screen.getByRole("button", { name: "Confirm Permanent Deletion" })
    );
    await waitFor(() => expect(onAccountDeleted).toHaveBeenCalledTimes(1));
  });
});
