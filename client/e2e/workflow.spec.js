import { expect, test } from "@playwright/test";

test("register -> dashboard -> new analysis (mocked LLM) -> live trace -> approve -> history -> delete", async ({
  page,
}) => {
  const uniqueEmail = `e2e-${Date.now()}@terravyn.test`;

  await page.goto("/");
  await expect(
    page.getByText("Compare global markets with evidence-backed research.")
  ).toBeVisible();
  await expect(page.getByText("API connected")).toBeVisible();

  // Navigate to dedicated /signup page and register.
  await page.getByRole("link", { name: "Get Started Free" }).click();
  await expect(page).toHaveURL(/\/signup$/);
  await page.getByLabel("Full Name").fill("E2E Analyst");
  await page.getByLabel("Email").fill(uniqueEmail);
  await page.getByLabel("Password").fill("StrongPass123!");
  await page.getByRole("button", { name: "Create Account" }).click();

  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByText("E2E Analyst")).toBeVisible();

  // Navigate to /new and launch a mocked LLM analysis.
  await page.getByRole("link", { name: "New Analysis" }).click();
  await expect(page).toHaveURL(/\/new$/);
  await page.getByLabel("Product").fill("E2E Smart Bottle");
  await page.getByLabel("Target Customer").fill("Urban commuters");
  await page.getByRole("button", { name: "Start Analysis" }).click();

  // Verify live SSE trace streaming updates on /analyses/:id.
  await expect(page).toHaveURL(/\/analyses\//);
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

  // Navigate to /history and verify persistence.
  await page.getByRole("link", { name: /^History \(\d+\)$/ }).click();
  await expect(page).toHaveURL(/\/history$/);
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
