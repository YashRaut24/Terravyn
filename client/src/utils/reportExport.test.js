import { describe, expect, it, vi } from "vitest";

import { makeAnalysis } from "../test/fixtures";
import {
  buildReportCsv,
  buildReportHtml,
  escapeCsvCell,
  printReportAsPdf,
} from "./reportExport";

describe("reportExport utilities", () => {
  it("neutralizes CSV formula injection and properly quotes commas", () => {
    expect(escapeCsvCell("=SUM(A1:A2)")).toBe("'=SUM(A1:A2)");
    expect(escapeCsvCell("+123")).toBe("'+123");
    expect(escapeCsvCell('hello, "world"')).toBe('"hello, ""world"""');
  });

  it("builds CSV with score table and safe citation URLs", () => {
    const analysis = makeAnalysis();
    analysis.agent_states["North America"].findings[0].source_url =
      "javascript:alert(1)";
    const csv = buildReportCsv(analysis);

    expect(csv).toContain("Score Table");
    expect(csv).toContain("North America");
    expect(csv).toContain("Citation");
    expect(csv).not.toContain("javascript:alert(1)");
  });

  it("builds HTML safely escaping untrusted markup and rejecting unsafe links", () => {
    const analysis = makeAnalysis({
      product: "Smart <script>alert(1)</script> Bottle",
    });
    analysis.agent_states["North America"].findings[0].source_url =
      "javascript:alert(2)";
    const html = buildReportHtml(analysis);

    expect(html).not.toContain("<script>alert(1)</script>");
    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).not.toContain("javascript:alert(2)");
    expect(html).toContain("Region Comparison");
  });

  it("opens print dialog for PDF export and returns false when popup blocked", () => {
    const printSpy = vi.fn();
    const fakePopup = {
      document: { open: vi.fn(), write: vi.fn(), close: vi.fn() },
      focus: vi.fn(),
      print: printSpy,
    };
    const openSpy = vi
      .spyOn(window, "open")
      .mockReturnValueOnce(fakePopup)
      .mockReturnValueOnce(null);

    expect(printReportAsPdf(makeAnalysis())).toBe(true);
    expect(printSpy).toHaveBeenCalledTimes(1);
    expect(printReportAsPdf(makeAnalysis())).toBe(false);

    openSpy.mockRestore();
  });
});
