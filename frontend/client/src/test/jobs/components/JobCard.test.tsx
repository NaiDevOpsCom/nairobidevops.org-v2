import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { JobCard } from "@/components/jobs/JobCard";
import type { Job } from "@/lib/jobsApi";

function job(overrides: Partial<Job> = {}): Job {
  return {
    id: 1,
    slug: "senior-sre-1",
    page_path: "/job/senior-sre-1",
    apply_path: "/job/out/1",
    is_affiliate: false,
    title: "Senior SRE",
    company: "Acme Cloud",
    role_type: "SRE",
    track: "core",
    location_type: "africa_remote",
    location_detail: null,
    eligibility: "africa_based",
    eligibility_evidence: null,
    verified: false,
    salary_min: null,
    salary_max: null,
    salary_currency: null,
    salary_period: null,
    tags: [],
    source: "Remotive",
    posted_at: new Date().toISOString(),
    closes_at: null,
    days_remaining: null,
    is_featured: false,
    ...overrides,
  };
}

function render(overrides: Partial<Job> = {}): string {
  return renderToStaticMarkup(<JobCard job={job(overrides)} />);
}

describe("JobCard identity", () => {
  it("links the title to the server-rendered job page", () => {
    const markup = render();
    expect(markup).toContain('href="/job/senior-sre-1"');
    expect(markup).toContain("Senior SRE");
    expect(markup).toContain("Acme Cloud");
    expect(markup).toContain("AC");
  });

  it("never links an unsafe page path", () => {
    const markup = render({ page_path: "https://evil.example/x" });
    expect(markup).not.toContain("evil.example");
    expect(markup).toContain("Senior SRE");
  });

  it("opens the tracked apply redirect in a new tab with sponsored rel", () => {
    const markup = render();
    expect(markup).toContain('href="/job/out/1"');
    expect(markup).toContain('target="_blank"');
    expect(markup).toContain('rel="noopener noreferrer sponsored"');
  });

  it("disables Apply when the apply path is not a /job/ path", () => {
    const markup = render({ apply_path: "//evil.example" });
    expect(markup).toContain("<button disabled");
    expect(markup).not.toContain("evil.example");
  });

  it("discloses affiliate links only when flagged", () => {
    expect(render({ is_affiliate: true })).toContain("Affiliate link");
    expect(render()).not.toContain("Affiliate link");
  });
});

describe("JobCard badges", () => {
  it.each([
    { eligibility: "africa_based", label: "Africa-based" },
    { eligibility: "open_worldwide", label: "Open worldwide" },
    { eligibility: "unclear", label: "Eligibility unclear" },
    { eligibility: "restricted", label: "Restricted" },
  ] as const)("labels eligibility $eligibility as $label", ({ eligibility, label }) => {
    expect(render({ eligibility })).toContain(label);
  });

  it("shows the verified badge only for verified listings", () => {
    expect(render({ verified: true })).toContain("Verified");
    expect(render({ verified: false })).not.toContain("Verified");
  });

  it("marks featured listings without changing the underlying data", () => {
    const markup = render({ is_featured: true });
    expect(markup).toContain("Featured");
    expect(markup).toContain("Senior SRE");
  });

  it("prefers location_detail, then a humanised location_type, then a fallback", () => {
    expect(render({ location_detail: "Nairobi, Kenya" })).toContain("Nairobi, Kenya");
    expect(render({ location_detail: null, location_type: "international_remote" })).toContain(
      "international remote"
    );
    expect(render({ location_detail: null, location_type: null })).toContain(
      "Location not specified"
    );
  });

  it("shows at most three tags plus the remainder count", () => {
    const markup = render({ tags: ["aws", "k8s", "terraform", "python", "go"] });
    for (const tag of ["aws", "k8s", "terraform"]) expect(markup).toContain(tag);
    expect(markup).toContain("+2");
    expect(markup).not.toContain("python");
  });

  it("names the source", () => {
    expect(render()).toContain("via Remotive");
  });
});

describe("JobCard salary", () => {
  it("says so when no salary is disclosed", () => {
    expect(render()).toContain("Salary not disclosed");
  });

  it("formats a disclosed range with its period", () => {
    const markup = render({
      salary_min: 1000,
      salary_max: 2000,
      salary_currency: "USD",
      salary_period: "monthly",
    });
    expect(markup).toContain("$1,000 – $2,000 / mo");
    expect(markup).not.toContain("Salary not disclosed");
  });
});

describe("JobCard urgency", () => {
  it("falls back to posted time when there is no closing date", () => {
    const markup = render({ closes_at: null, days_remaining: null });
    expect(markup).toContain("Just now");
  });

  it.each([
    { days: 0, label: "Closing today" },
    { days: 3, label: "Closes in 3d — act fast" },
    { days: 10, label: "Closes in 10d" },
    { days: 30, label: "Closes in 30d" },
  ])("renders urgency for $days days remaining", ({ days, label }) => {
    const markup = render({
      closes_at: "2026-12-31T00:00:00Z",
      days_remaining: days,
    });
    expect(markup).toContain(label);
  });
});

describe("JobCard accessibility", () => {
  it("names each Apply link after its own role and warns about the new tab", () => {
    const container = document.createElement("div");
    container.innerHTML = render({ title: "Senior SRE", company: "Acme Cloud" }); // nosemgrep project-ts-no-inner-html-assignment # test fixture: intentional HTML render for accessibility assertions

    const apply = container.querySelector('a[href="/job/out/1"]');
    // Twenty links all called "Apply" are indistinguishable in a screen reader's link list.
    expect(apply?.textContent?.replace(/\u00a0/g, " ")).toBe(
      "Apply → for Senior SRE at Acme Cloud (opens in a new tab)"
    );
    // The visible label stays the first words of the name, so voice control still finds it.
    expect(apply?.textContent?.startsWith("Apply")).toBe(true);
    expect(apply?.querySelector('[aria-hidden="true"]')?.textContent?.trim()).toBe("→");
    expect(apply?.querySelector(".sr-only")?.textContent).toBe(
      " for Senior SRE at Acme Cloud (opens in a new tab)"
    );
  });

  it.each([
    { name: "the Restricted badge", overrides: { eligibility: "restricted" as const } },
    {
      name: "the Closing today notice",
      overrides: { closes_at: "2026-12-31T00:00:00Z", days_remaining: 0 },
    },
  ])("does not set $name in the low-contrast destructive red", ({ overrides }) => {
    // text-destructive is 3.78:1 on white; small text needs 4.5:1 (WCAG 1.4.3).
    expect(render(overrides)).not.toMatch(/\btext-destructive\b/);
  });

  it("hides the decorative star from assistive technology", () => {
    const container = document.createElement("div");
    container.innerHTML = render({ is_featured: true }); // nosemgrep project-ts-no-inner-html-assignment # test fixture: intentional HTML render for star visibility assertions
    const star = [...container.querySelectorAll("span")].find((s) => s.textContent === "⭐");
    expect(star?.getAttribute("aria-hidden")).toBe("true");
  });
});
