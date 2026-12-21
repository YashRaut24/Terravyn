import { expect, test } from "@playwright/test";

test("register -> create analysis (mocked LLM) -> live trace -> approve -> history -> delete", async ({
  page,
}) => {
  const uniqueEmail = `e2e-${Date.now()}@terravyn.test`;

  await page.goto("/");
  await expect(page.getByText("Sign In to Terravyn")).toBeVisible();
  await expect(page.getByText("API connected")).toBeVisible();

  // Register a new account (HttpOnly session cookie set by real FastAPI).
  await page.getByRole("tab", { name: "Create Account" }).click();
  await page.getByLabel("Full Name").fill("E2E Analyst");
  await page.getByLabel("Email").fill(uniqueEmail);
  await page.getByLabel("Password").fill("StrongPass123!");
  await page.getByRole("button", { name: "Create Account" }).click();

  await expect(page.getByText("New Market-Entry Analysis")).toBeVisible();
  await expect(page.getByText("E2E Analyst")).toBeVisible();

  // Create a new analysis backed by the deterministic mocked LLM.
  await page.getByLabel("Product").fill("E2E Smart Bottle");
  await page.getByLabel("Target Customer").fill("Urban commuters");
  await page.getByRole("button", { name: "Start Analysis" }).click();

  // Verify live SSE trace streaming updates the UI.
  await expect(
    page.getByText("Live Research Trace — E2E Smart Bottle")
  ).toBeVisible();
  await expect(
    page.getByText(/Planned research for E2E Smart Bottle/)
  ).toBeVisible();

  // Wait for completion and grounded report rendering.
  await expect(
    page.getByText("Review & Approve Market-Entry Plan")
  ).toBeVisible();
  await expect(page.getByText("82.50 / 100")).toBeVisible();
  await expect(page.getByText("Market-Entry Report")).toBeVisible();

  // Approve the analysis.
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Decision Approved")).toBeVisible();

  // Navigate to History and verify persistence.
  await page.getByRole("button", { name: /^History \(\d+\)$/ }).click();
  await expect(page.getByText("Analysis History")).toBeVisible();
  await expect(page.getByText("E2E Smart Bottle")).toBeVisible();
  await expect(page.getByText("approved").first()).toBeVisible();

  // Delete the analysis with inline confirmation.
  await page.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(
    page.getByText(/No analyses have been saved yet/)
  ).toBeVisible();
});
