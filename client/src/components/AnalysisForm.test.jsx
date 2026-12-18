import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { makeAnalysis } from "../test/fixtures";
import { AnalysisForm } from "./AnalysisForm";

describe("AnalysisForm", () => {
  it("validates required inputs and maximum region cap", async () => {
    const user = userEvent.setup();
    const createSpy = vi.spyOn(api, "createAnalysis");

    render(<AnalysisForm onCreated={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: "Start Analysis" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Please enter a product name or description."
    );

    await user.type(screen.getByLabelText("Product"), "Smart Bottle");
    await user.click(screen.getByRole("button", { name: "Start Analysis" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Please enter a target customer segment."
    );

    await user.click(screen.getByRole("button", { name: /South Asia/ }));
    await user.click(screen.getByRole("button", { name: /Southeast Asia/ }));
    await user.type(screen.getByLabelText("Target Regions"), "Latin America");
    await user.click(screen.getByRole("button", { name: "Add Region" }));

    await user.type(screen.getByLabelText("Target Regions"), "Nordics");
    await user.click(screen.getByRole("button", { name: "Add Region" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "You can compare up to 5 regions per analysis."
    );
    expect(createSpy).not.toHaveBeenCalled();
  });

  it("submits custom regions added inline and resets fields after creation", async () => {
    const user = userEvent.setup();
    const created = makeAnalysis({
      id: "analysis-new",
      regions: ["North America", "Western Europe", "Latin America"],
    });
    const createSpy = vi
      .spyOn(api, "createAnalysis")
      .mockResolvedValueOnce(created);
    const onCreated = vi.fn();

    render(<AnalysisForm onCreated={onCreated} />);

    await user.type(screen.getByLabelText("Product"), "  Solar Charger  ");
    await user.click(screen.getByRole("button", { name: "premium" }));
    await user.type(screen.getByLabelText("Target Customer"), "  Campers  ");
    await user.type(screen.getByLabelText("Target Regions"), "Latin America");
    await user.click(screen.getByRole("button", { name: "Start Analysis" }));

    expect(createSpy).toHaveBeenCalledWith({
      product: "Solar Charger",
      price_band: "premium",
      target_customer: "Campers",
      regions: ["North America", "Western Europe", "Latin America"],
    });
    expect(onCreated).toHaveBeenCalledWith(created);
    expect(screen.getByLabelText("Product")).toHaveValue("");
    expect(screen.getByLabelText("Target Customer")).toHaveValue("");
  });

  it("displays API errors cleanly if submission fails", async () => {
    const user = userEvent.setup();
    vi.spyOn(api, "createAnalysis").mockRejectedValueOnce(
      new Error("Rate limit exceeded")
    );

    render(<AnalysisForm onCreated={vi.fn()} />);
    await user.type(screen.getByLabelText("Product"), "Smart Bottle");
    await user.type(screen.getByLabelText("Target Customer"), "Runners");
    await user.click(screen.getByRole("button", { name: "Start Analysis" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Rate limit exceeded");
  });
});
