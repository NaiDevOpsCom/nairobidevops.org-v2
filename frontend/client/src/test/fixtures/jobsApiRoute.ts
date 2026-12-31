// Deterministic jobs API route mock for Playwright tests.
// Intercepts every `/job/api/jobs` request (any origin) so browser tests never
// reach production or a local backend.

import type { Page } from "@playwright/test";

import { buildJobsResponse, sampleJobs } from "./jobsApi";

export interface JobsApiMock {
  readonly requests: string[];
}

export async function installJobsApiMock(page: Page): Promise<JobsApiMock> {
  const requests: string[] = [];

  await page.route("**/job/api/jobs*", async (route) => {
    const url = new URL(route.request().url());
    requests.push(url.toString());

    const query = (url.searchParams.get("q") ?? "").trim().toLowerCase();
    const tracks = (url.searchParams.get("track") ?? "").split(",").filter(Boolean);

    let jobs = sampleJobs;
    if (query) {
      jobs = jobs.filter((job) =>
        [job.title, job.company, ...job.tags].join(" ").toLowerCase().includes(query)
      );
    }
    if (tracks.length > 0) {
      jobs = jobs.filter((job) => tracks.includes(job.track));
    }

    await route.fulfill({
      status: 200,
      headers: {
        "access-control-allow-origin": "*",
        "cache-control": "no-store",
        "content-type": "application/json",
      },
      body: JSON.stringify(buildJobsResponse({ jobs })),
    });
  });

  return { requests };
}
