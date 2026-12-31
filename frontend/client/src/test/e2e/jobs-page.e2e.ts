import { expect, test } from "@playwright/test";

import { installJobsApiMock } from "../fixtures/jobsApiRoute";

test.describe("jobs page", () => {
  test.beforeEach(async ({ page }) => {
    await installJobsApiMock(page);
    await page.goto("/jobs");
  });

  test("lists jobs from the API with stats and tracked apply links", async ({ page }) => {
    await expect(
      page.getByRole("heading", { name: "DevOps Jobs for African Engineers", level: 1 })
    ).toBeVisible();
    await expect(page.locator('[role="status"][aria-live="polite"]')).toContainText(
      "2 roles found"
    );
    await expect(
      page.getByRole("heading", { name: "Senior DevOps Engineer", level: 3 })
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: "Site Reliability Engineer" })).toBeVisible();
    await expect(page.getByText("2 open roles")).toBeVisible();
    await expect(
      page.getByRole("link", { name: /Apply for Senior DevOps Engineer/ })
    ).toHaveAttribute("href", "/job/out/1");
  });

  test("search narrows the listing and sends the query to the API", async ({ page }) => {
    await page.getByRole("searchbox", { name: "Search jobs" }).fill("kubernetes");

    await expect(page.locator('[role="status"][aria-live="polite"]')).toContainText("1 role found");
    await expect(page.getByRole("heading", { name: "Senior DevOps Engineer" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Site Reliability Engineer" })).toHaveCount(0);
  });

  test("quick filter toggles its accessible pressed state", async ({ page }) => {
    const filter = page.getByRole("button", { name: /Africa-friendly/ });
    await expect(filter).toHaveAttribute("aria-pressed", "false");

    await filter.click();
    await expect(filter).toHaveAttribute("aria-pressed", "true");
  });
});
