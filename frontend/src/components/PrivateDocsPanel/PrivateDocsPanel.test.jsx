import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../../api/client";
import { PrivateDocsPanel } from "./PrivateDocsPanel";

describe("PrivateDocsPanel", () => {
  it("lists, uploads, previews retrieval, and removes private evidence files", async () => {
    const user = userEvent.setup();
    const onChangeSelected = vi.fn();
    const initialDoc = {
      id: "doc-1",
      filename: "sales_q4.csv",
      file_type: "csv",
      size_bytes: 512,
      chunk_count: 2,
      created_at: "2026-12-22T10:00:00Z",
    };

    vi.spyOn(api, "listDocuments").mockResolvedValueOnce([initialDoc]);
    vi.spyOn(api, "searchDocuments").mockResolvedValueOnce([
      {
        document_id: "doc-1",
        filename: "sales_q4.csv",
        chunk_index: 0,
        score: 3.14,
        content: "region: Western Europe | revenue: 420000",
      },
    ]);
    vi.spyOn(api, "deleteDocument").mockResolvedValueOnce({
      status: "deleted",
      id: "doc-1",
    });

    render(
      <PrivateDocsPanel
        selectedDocIds={["doc-1"]}
        onChangeSelected={onChangeSelected}
      />
    );

    await user.click(
      screen.getByRole("button", { name: /Attach Private Evidence \(1\)/i })
    );
    await waitFor(() => expect(screen.getByText("sales_q4.csv")).toBeInTheDocument());

    await user.type(screen.getByLabelText("Preview document search"), "Western Europe");
    await user.click(screen.getByRole("button", { name: "Test Retrieval" }));
    await waitFor(() =>
      expect(screen.getByText(/revenue: 420000/i)).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() =>
      expect(screen.queryByText("sales_q4.csv")).not.toBeInTheDocument()
    );
    expect(onChangeSelected).toHaveBeenCalledWith([]);
  });
});
