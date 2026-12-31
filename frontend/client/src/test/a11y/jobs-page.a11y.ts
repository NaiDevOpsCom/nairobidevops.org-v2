import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { installJobsApiMock } from "../fixtures/jobsApiRoute";

const BLOCKING_IMPACTS = new Set(["critical", "serious"]);

async function getHeadingLevels(page: Page): Promise<number[]> {
  return page
    .locator("h1, h2, h3, h4, h5, h6")
    .evaluateAll((els) => els.map((el) => Number(el.tagName.slice(1))));
}

test.describe("jobs page accessibility", () => {
  test.beforeEach(async ({ page }) => {
    await installJobsApiMock(page);
    await page.goto("/jobs");
    await expect(
      page.getByRole("heading", { name: "Senior DevOps Engineer", level: 3 })
    ).toBeVisible();
  });

  test("has a valid heading outline (exactly one h1, no skipped levels)", async ({ page }) => {
    const levels = await getHeadingLevels(page);
    const h1Count = levels.filter((l) => l === 1).length;
    expect(h1Count).toBe(1);

    let previous = 0;
    for (const level of levels) {
      expect(level).toBeLessThanOrEqual(previous + 1);
      previous = level;
    }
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
