import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as api from "../../api/client";
import { makeAnalysis, makeUser } from "../../test/fixtures";
import { CommentsPanel } from "./CommentsPanel";

class MockWebSocket {
  static OPEN = 1;
  static instances = [];

  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    this.onopen = null;
    this.onmessage = null;
    this.onerror = null;
    this.onclose = null;
    MockWebSocket.instances.push(this);
  }

  open() {
    this.readyState = MockWebSocket.OPEN;
    this.onopen?.({});
  }

  emit(payload) {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }

  send(data) {
    this.sent.push(JSON.parse(data));
  }

  close() {
    this.readyState = 3;
    this.onclose?.({});
  }
}

describe("CommentsPanel", () => {
  afterEach(() => {
    MockWebSocket.instances = [];
    vi.unstubAllGlobals();
  });

  it("loads, posts, and deletes approval-gate comments via REST fallback when WS is unavailable", async () => {
    vi.stubGlobal("WebSocket", undefined);
    const user = userEvent.setup();
    const currentUser = makeUser({ id: "u1", name: "Alice" });
    const analysis = makeAnalysis({ id: "cmt-run-1", owner_id: "u1" });

    vi.spyOn(api, "listAnalysisComments").mockResolvedValueOnce([]);
    vi.spyOn(api, "listWorkspaces").mockResolvedValueOnce([]);
    const postSpy = vi.spyOn(api, "postAnalysisComment").mockResolvedValueOnce({
      id: "c1",
      analysis_id: "cmt-run-1",
      author_id: "u1",
      author_name: "Alice",
      author_role: "owner",
      body: "Ready for final sign-off.",
      created_at: "2026-12-22T11:00:00Z",
    });
    const delSpy = vi
      .spyOn(api, "deleteAnalysisComment")
      .mockResolvedValueOnce({ status: "deleted", id: "c1" });

    render(
      <CommentsPanel
        analysis={analysis}
        currentUser={currentUser}
        onAnalysisUpdated={vi.fn()}
        onNotify={vi.fn()}
      />
    );

    await user.type(
      screen.getByLabelText("Add approval comment"),
      "Ready for final sign-off."
    );
    await user.click(screen.getByRole("button", { name: "Post Comment" }));

    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith("cmt-run-1", "Ready for final sign-off.")
    );
    expect(screen.getByText("Ready for final sign-off.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(delSpy).toHaveBeenCalledWith("cmt-run-1", "c1"));
    expect(screen.queryByText("Ready for final sign-off.")).not.toBeInTheDocument();
  });

  it("streams live presence, typing, comments, and deletions over WebSocket", async () => {
    vi.stubGlobal("WebSocket", MockWebSocket);
    const user = userEvent.setup();
    const currentUser = makeUser({ id: "u1", name: "Alice" });
    const analysis = makeAnalysis({ id: "cmt-ws-1", owner_id: "u1" });

    vi.spyOn(api, "listAnalysisComments").mockResolvedValueOnce([]);
    vi.spyOn(api, "listWorkspaces").mockResolvedValueOnce([]);

    render(
      <CommentsPanel
        analysis={analysis}
        currentUser={currentUser}
        onAnalysisUpdated={vi.fn()}
        onNotify={vi.fn()}
      />
    );

    expect(MockWebSocket.instances).toHaveLength(1);
    const ws = MockWebSocket.instances[0];
    expect(ws.url).toContain("/api/v1/analyses/cmt-ws-1/comments/ws");

    act(() => {
      ws.open();
      ws.emit({ type: "connected", online_count: 2 });
      ws.emit({ type: "typing", user_id: "u2", name: "Bob" });
    });

    expect(screen.getByText("Live chat · 2 online")).toBeInTheDocument();
    expect(screen.getByText("Bob is typing...")).toBeInTheDocument();

    act(() => {
      ws.emit({
        type: "comment_created",
        comment: {
          id: "c-bob",
          analysis_id: "cmt-ws-1",
          author_id: "u2",
          author_name: "Bob",
          author_role: "viewer",
          body: "Looks solid!",
          created_at: "2026-12-24T16:40:00Z",
        },
      });
    });

    expect(screen.getByText("Looks solid!")).toBeInTheDocument();
    expect(screen.queryByText("Bob is typing...")).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Add approval comment"), "Agreed!");
    await user.click(screen.getByRole("button", { name: "Post Comment" }));

    expect(ws.sent).toContainEqual({ type: "comment", body: "Agreed!" });

    act(() => {
      ws.emit({ type: "comment_deleted", comment_id: "c-bob" });
    });
    expect(screen.queryByText("Looks solid!")).not.toBeInTheDocument();
  });
});
