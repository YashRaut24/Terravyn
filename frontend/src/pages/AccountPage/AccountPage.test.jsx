import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../../api/client";
import { makeUser } from "../../test/fixtures";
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

  it("updates display name, changes password, displays quota, and revokes sessions", async () => {
    const user = userEvent.setup();
    const accountUser = makeUser({ name: "Alex Old", email_verified: true });
    const onUserUpdated = vi.fn();

    vi.spyOn(api, "getUserQuota").mockResolvedValueOnce({
      window_seconds: 3600,
      buckets: [
        {
          scope: "create_analysis",
          used: 3,
          limit: 10,
          remaining: 7,
          window_seconds: 3600,
        },
        {
          scope: "what_if_pricing",
          used: 1,
          limit: 20,
          remaining: 19,
          window_seconds: 3600,
        },
      ],
    });
    vi.spyOn(api, "listActiveSessions").mockResolvedValueOnce([
      {
        id: "sess-curr-1111",
        created_at: "2026-12-22T09:00:00Z",
        expires_at: "2026-12-29T09:00:00Z",
        is_current: true,
      },
      {
        id: "sess-other-2222",
        created_at: "2026-12-21T09:00:00Z",
        expires_at: "2026-12-28T09:00:00Z",
        is_current: false,
      },
    ]);
    const nameSpy = vi
      .spyOn(api, "updateProfileName")
      .mockResolvedValueOnce({ ...accountUser, name: "Alex New" });
    const pwSpy = vi.spyOn(api, "changePassword").mockResolvedValueOnce({
      status: "password_changed",
      message: "Password updated. All other active sessions have been revoked.",
    });
    const revokeSpy = vi
      .spyOn(api, "revokeSession")
      .mockResolvedValueOnce({ status: "revoked", id: "sess-other-2222" });

    render(
      <AccountPage
        user={accountUser}
        onUserUpdated={onUserUpdated}
        onAccountDeleted={vi.fn()}
        onNotify={vi.fn()}
      />
    );

    await waitFor(() =>
      expect(screen.getByText("3 / 10 used (7 left)")).toBeInTheDocument()
    );
    expect(screen.getByText("1 / 20 used (19 left)")).toBeInTheDocument();
    expect(screen.getByText("Current")).toBeInTheDocument();

    await user.clear(screen.getByLabelText("Full Name"));
    await user.type(screen.getByLabelText("Full Name"), "Alex New");
    await user.click(screen.getByRole("button", { name: "Save Name" }));
    await waitFor(() => expect(nameSpy).toHaveBeenCalledWith("Alex New"));
    expect(onUserUpdated).toHaveBeenCalledWith({ ...accountUser, name: "Alex New" });

    await user.click(screen.getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(revokeSpy).toHaveBeenCalledWith("sess-other-2222"));

    await user.type(screen.getByLabelText("Current Password"), "OldPass123!");
    await user.type(screen.getByLabelText("New Password"), "NewPass456!");
    await user.click(screen.getByRole("button", { name: "Update Password" }));
    await waitFor(() =>
      expect(pwSpy).toHaveBeenCalledWith({
        currentPassword: "OldPass123!",
        newPassword: "NewPass456!",
      })
    );
  });
});
