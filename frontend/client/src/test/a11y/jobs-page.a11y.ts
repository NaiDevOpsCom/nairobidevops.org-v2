import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import { installJobsApiMock } from "../fixtures/jobsApiRoute";

const BLOCKING_IMPACTS = new Set(["critical", "serious"]);

test.describe("jobs page accessibility", () => {
  test.beforeEach(async ({ page }) => {
    await installJobsApiMock(page);
    await page.goto("/jobs");
    await expect(
      page.getByRole("heading", { name: "Senior DevOps Engineer", level: 3 })
    ).toBeVisible();
  });

  test("has no critical or serious axe violations", async ({ page }) => {
    const results = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
      .analyze();

    const blocking = results.violations.filter((violation) =>
      BLOCKING_IMPACTS.has(violation.impact ?? "")
    );

    expect(
      blocking,
      JSON.stringify(
        blocking.map((violation) => ({
          id: violation.id,
          impact: violation.impact,
          help: violation.help,
          nodes: violation.nodes.map((node) => node.target),
        })),
        null,
        2
      )
    ).toEqual([]);
  });
});
