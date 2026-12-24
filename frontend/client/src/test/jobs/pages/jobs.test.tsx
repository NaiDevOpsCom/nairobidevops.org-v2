import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { UseJobsResult } from "@/hooks/useJobs";
import { DEFAULT_FILTERS } from "@/lib/jobFilters";
import type { Job, JobsFacets, JobsStats } from "@/lib/jobsApi";
import { chooseOption, cleanupMounted, click, mount, text, typeInto } from "@/test/reactHarness";

// The page's only I/O is useJobs; every other dependency is presentation or
// chrome (nav, footer, document head) that would drag in wouter/helmet.
vi.mock("@/hooks/useJobs", () => ({ useJobs: vi.fn() }));
vi.mock("@/components/Navbar", () => ({ default: () => <nav data-testid="navbar" /> }));
vi.mock("@/components/Footer", () => ({ default: () => <footer data-testid="footer" /> }));
vi.mock("@/components/SEO", () => ({ default: () => null }));

const { useJobs } = await import("@/hooks/useJobs");
const { default: Jobs } = await import("@/pages/jobs");

const useJobsMock = vi.mocked(useJobs);

const EMPTY_STATS: JobsStats = {
  open_count: 0,
  closing_this_week: 0,
  last_synced_at: null,
};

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
    verified: true,
    salary_min: 1000,
    salary_max: 2000,
    salary_currency: "USD",
    salary_period: "monthly",
    tags: ["aws"],
    source: "Remotive",
    posted_at: new Date().toISOString(),
    closes_at: null,
    days_remaining: null,
    is_featured: false,
    ...overrides,
  };
}

function result(overrides: Partial<UseJobsResult> = {}): UseJobsResult {
  return {
    jobs: [],
    total: 0,
    page: 1,
    totalPages: 0,
    stats: EMPTY_STATS,
    facets: {} as JobsFacets,
    sourceStatus: [],
    isLoading: false,
    isFetching: false,
    isError: false,
    isStale: false,
    refetch: vi.fn(),
    ...overrides,
  };
}

function latestFilters() {
  return useJobsMock.mock.calls.at(-1)?.[0];
}

beforeEach(() => {
  useJobsMock.mockReset();
  useJobsMock.mockReturnValue(result());
  Object.defineProperty(window, "scrollTo", { value: vi.fn(), writable: true });
});

afterEach(async () => {
  await cleanupMounted();
});

describe("jobs page: first load", () => {
  it("asks useJobs for the default filters", async () => {
    await mount(<Jobs />);
    expect(useJobsMock).toHaveBeenCalledWith(DEFAULT_FILTERS);
  });

  it("shows six skeletons and a Loading status while nothing is known yet", async () => {
    useJobsMock.mockReturnValue(result({ isLoading: true }));
    const { container } = await mount(<Jobs />);

    expect(container.querySelectorAll('[class*="animate-pulse"]')).toHaveLength(6);
    expect(text(container)).toContain("Loading…");
    expect(container.querySelector('[role="alert"]')).toBeNull();
  });

  it("marks the listing region busy while a background refresh runs", async () => {
    useJobsMock.mockReturnValue(result({ isFetching: true, jobs: [job()], total: 1 }));
    const { container } = await mount(<Jobs />);

    expect(
      container.querySelector('[aria-labelledby="job-listings-heading"]')?.getAttribute("aria-busy")
    ).toBe("true");
    expect(text(container)).toContain("updating…");
  });
});

describe("jobs page: failure", () => {
  it("shows a real alert, never the empty state, and retries on demand", async () => {
    const refetch = vi.fn();
    useJobsMock.mockReturnValue(result({ isError: true, refetch }));
    const { container } = await mount(<Jobs />);

    const alert = container.querySelector('[role="alert"]');
    expect(alert?.textContent).toContain("Job listings temporarily unavailable");
    expect(text(container)).toContain("Unavailable");
    expect(text(container)).not.toContain("No roles match your filters");
    // The stats bar refuses to print a client-derived 0 when the API failed.
    expect(text(container)).not.toContain("0 open roles");

    const retry = [...container.querySelectorAll("button")].find(
      (b) => (b.textContent ?? "").trim() === "Retry"
    );
    await click(retry!);

    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("explains saved results and offers the same retry when stale", async () => {
    const refetch = vi.fn();
    useJobsMock.mockReturnValue(result({ isStale: true, jobs: [job()], total: 1, refetch }));
    const { container } = await mount(<Jobs />);

    expect(text(container)).toContain("Showing saved results");

    const retry = [...container.querySelectorAll("button")].find(
      (b) => (b.textContent ?? "").trim() === "Retry"
    );
    await click(retry!);
    expect(refetch).toHaveBeenCalledTimes(1);
  });
});

describe("jobs page: empty and results", () => {
  it("offers a clear-all escape from an empty result set", async () => {
    const { container } = await mount(<Jobs />);

    expect(text(container)).toContain("No roles match your filters");

    const search = container.querySelector('input[type="search"]') as HTMLInputElement;
    await typeInto(search, "kubernetes");
    expect(latestFilters()).toMatchObject({ q: "kubernetes", page: 1 });

    const clear = [...container.querySelectorAll("button")].find(
      (b) => (b.textContent ?? "").trim() === "Clear all filters"
    );
    await click(clear!);

    expect(latestFilters()).toEqual(DEFAULT_FILTERS);
  });

  it("renders results, the featured marker and the pagination footer", async () => {
    useJobsMock.mockReturnValue(
      result({
        jobs: [job({ is_featured: true }), job({ id: 2, slug: "s-2", title: "Platform Lead" })],
        total: 2,
        totalPages: 3,
      })
    );
    const { container } = await mount(<Jobs />);

    const rendered = text(container);
    expect(rendered).toContain("Senior SRE");
    expect(rendered).toContain("Platform Lead");
    expect(rendered).toContain("Featured Opportunities");
    expect(rendered).toContain("2 roles found");
    expect(container.querySelector('nav[aria-label="Pagination"]')).not.toBeNull();
  });

  it("says 'role' in the singular and hides pagination for one page", async () => {
    useJobsMock.mockReturnValue(result({ jobs: [job()], total: 1, totalPages: 1 }));
    const { container } = await mount(<Jobs />);

    expect(text(container)).toContain("1 role found");
    expect(container.querySelector('nav[aria-label="Pagination"]')).toBeNull();
    expect(text(container)).not.toContain("Featured Opportunities");
  });

  it("scrolls to the top and re-queries when a page number is chosen", async () => {
    useJobsMock.mockReturnValue(result({ jobs: [job()], total: 40, totalPages: 3, page: 1 }));
    const { container } = await mount(<Jobs />);

    const pageTwo = [...container.querySelectorAll("nav button")].find(
      (b) => (b.textContent ?? "").trim() === "2"
    );
    await click(pageTwo!);

    expect(latestFilters()).toMatchObject({ page: 2 });
    expect(window.scrollTo).toHaveBeenCalledWith({ top: 0, behavior: "smooth" });
  });

  it("shows the API's own counts and freshness rather than counting client-side", async () => {
    useJobsMock.mockReturnValue(
      result({
        jobs: [job()],
        total: 1,
        stats: { open_count: 42, closing_this_week: 5, last_synced_at: null },
      })
    );
    const { container } = await mount(<Jobs />);

    expect(text(container)).toContain("42 open roles");
    expect(text(container)).toContain("5 closing this week");
    // formatAgo treats a missing timestamp as unknown, never as "just now".
    expect(text(container)).toContain("Updated —");
  });

  it("warns when a source is degraded without hiding the other listings", async () => {
    useJobsMock.mockReturnValue(
      result({
        jobs: [job()],
        total: 1,
        sourceStatus: [
          { slug: "remotive", name: "Remotive", status: "degraded", last_success_at: null },
        ],
      })
    );
    const { container } = await mount(<Jobs />);

    expect(text(container)).toContain("Remotive is temporarily unavailable");
    expect(text(container)).toContain("Senior SRE");
  });
});

describe("jobs page: filter interactions", () => {
  it("toggles the Africa-friendly pill and resets to page 1", async () => {
    const { container } = await mount(<Jobs />);

    const pill = [...container.querySelectorAll("button")].find(
      (b) => (b.textContent ?? "").trim() === "✓ Africa-friendly"
    );
    expect(pill?.getAttribute("aria-pressed")).toBe("false");

    await click(pill!);

    expect(latestFilters()).toMatchObject({
      eligibility: ["africa_based", "open_worldwide"],
      page: 1,
    });
  });

  it("removes both eligibility values when the active pill is clicked again", async () => {
    useJobsMock.mockImplementation(() => result({ jobs: [job()], total: 1 }));
    const { container, rerender } = await mount(<Jobs />);

    const pill = () =>
      [...container.querySelectorAll("button")].find(
        (b) => (b.textContent ?? "").trim() === "✓ Africa-friendly"
      )!;

    await click(pill());
    expect(latestFilters()).toMatchObject({
      eligibility: ["africa_based", "open_worldwide"],
    });

    await click(pill());
    expect(latestFilters()).toMatchObject({ eligibility: [] });

    // A rerender keeps the selection stable: the component never derives its
    // own copy of the filter state.
    await rerender(<Jobs />);
    expect(latestFilters()).toMatchObject({ eligibility: [] });
  });

  it("toggles a quick location pill from the hero and from the sidebar alike", async () => {
    const { container } = await mount(<Jobs />);

    const quick = [...container.querySelectorAll("button")].filter(
      (b) => (b.textContent ?? "").trim() === "Africa Remote"
    );
    expect(quick.length).toBeGreaterThanOrEqual(1);

    await click(quick[0]);
    expect(latestFilters()).toMatchObject({ location_type: ["africa_remote"], page: 1 });
  });

  it("clears the search box without touching the rest of the filters", async () => {
    const { container } = await mount(<Jobs />);

    const search = container.querySelector('input[type="search"]') as HTMLInputElement;
    await typeInto(search, "terraform");
    await click(container.querySelector('[aria-label="Clear search"]'));

    expect(latestFilters()).toMatchObject({ q: "", page: 1 });
  });

  it("keeps the search capped at 100 characters in the DOM contract", async () => {
    const { container } = await mount(<Jobs />);
    const search = container.querySelector('input[type="search"]') as HTMLInputElement;

    expect(search.maxLength).toBe(100);
    expect(search.getAttribute("aria-label")).toBe("Search jobs");
  });

  it("changes sort through the desktop select and resets paging", async () => {
    const { container } = await mount(<Jobs />);
    const select = container.querySelector("#sort-desktop") as HTMLSelectElement;

    await chooseOption(select, "closing_soon");

    expect(latestFilters()).toMatchObject({ sort: "closing_soon", page: 1 });
  });

  it("offers the same sort choices in the mobile sheet", async () => {
    const { container } = await mount(<Jobs />);
    const select = container.querySelector("#sort-mobile") as HTMLSelectElement;

    expect([...select.options].map((o) => o.value)).toEqual(
      [...(container.querySelector("#sort-desktop") as HTMLSelectElement).options].map(
        (o) => o.value
      )
    );

    await chooseOption(select, "salary_desc");

    expect(latestFilters()).toMatchObject({ sort: "salary_desc", page: 1 });
  });

  it("offers Relevance only when a query is present, in both sort selects", async () => {
    const { container } = await mount(<Jobs />);
    const desktop = container.querySelector("#sort-desktop") as HTMLSelectElement;
    const mobile = container.querySelector("#sort-mobile") as HTMLSelectElement;

    expect([...desktop.options].map((o) => o.value)).not.toContain("relevance");
    expect([...mobile.options].map((o) => o.value)).not.toContain("relevance");

    const search = container.querySelector('input[type="search"]') as HTMLInputElement;
    await typeInto(search, "sre");

    expect([...desktop.options].map((o) => o.value)).toContain("relevance");
    expect([...mobile.options].map((o) => o.value)).toContain("relevance");
  });

  it("resets a relevance sort to newest when the clear-search button empties the query", async () => {
    const { container } = await mount(<Jobs />);
    const search = container.querySelector('input[type="search"]') as HTMLInputElement;

    await typeInto(search, "sre");
    await chooseOption(container.querySelector("#sort-desktop") as HTMLSelectElement, "relevance");
    expect(latestFilters()).toMatchObject({ q: "sre", sort: "relevance" });

    await click(container.querySelector('[aria-label="Clear search"]'));

    expect(latestFilters()).toMatchObject({ q: "", sort: "newest", page: 1 });
    expect(
      [...(container.querySelector("#sort-desktop") as HTMLSelectElement).options].map(
        (o) => o.value
      )
    ).not.toContain("relevance");
  });

  it("keeps relevance for non-empty query edits but drops it when typing empties the query", async () => {
    const { container } = await mount(<Jobs />);
    const search = container.querySelector('input[type="search"]') as HTMLInputElement;

    await typeInto(search, "sre");
    await chooseOption(container.querySelector("#sort-desktop") as HTMLSelectElement, "relevance");

    await typeInto(search, "sre devops");
    expect(latestFilters()).toMatchObject({ q: "sre devops", sort: "relevance" });

    await typeInto(search, "");
    expect(latestFilters()).toMatchObject({ q: "", sort: "newest", page: 1 });
  });

  it("toggles a role provided by the API facets", async () => {
    useJobsMock.mockReturnValue(
      result({ facets: { role_type: { "Cloud Engineer": 2, "AI/ML Engineer": 1 } } })
    );
    const { container } = await mount(<Jobs />);

    const label = [...container.querySelectorAll('label[for^="sidebar-"]')].find((l) =>
      (l.textContent ?? "").includes("Cloud Engineer")
    );
    expect(label).toBeTruthy();
    await click(label!.querySelector('[role="checkbox"]'));

    expect(latestFilters()).toMatchObject({ role_type: ["Cloud Engineer"], page: 1 });
  });

  it("counts the new experience and posted-within filters in the active total", async () => {
    const { container } = await mount(<Jobs />);

    await chooseOption(
      container.querySelector("#sidebar-experience") as HTMLSelectElement,
      "senior"
    );
    expect(text(container)).toContain("1 active");

    await chooseOption(
      container.querySelector("#sidebar-posted-within") as HTMLSelectElement,
      "30d"
    );
    expect(text(container)).toContain("2 active");
    expect(latestFilters()).toMatchObject({ experience: "senior", posted_within: "30d", page: 1 });
  });
});

describe("jobs page: accessibility and layout", () => {
  it("labels the quick filters as a group and the sidebar as a Filters landmark", async () => {
    const { container } = await mount(<Jobs />);

    const group = [...container.querySelectorAll("fieldset")].find(
      (f) => f.querySelector("legend")?.textContent === "Quick filters"
    );
    expect(group?.querySelectorAll("button[aria-pressed]").length).toBeGreaterThan(1);
    expect(container.querySelector('aside[aria-label="Filters"]')).not.toBeNull();
  });

  it("hides the tick on the active Africa-friendly pill from assistive technology", async () => {
    const { container } = await mount(<Jobs />);
    const pill = [...container.querySelectorAll("button[aria-pressed]")].find((b) =>
      (b.textContent ?? "").includes("Africa-friendly")
    )!;

    await click(pill);

    // aria-pressed already says it is on; "check mark Africa-friendly" is noise.
    expect(pill.getAttribute("aria-pressed")).toBe("true");
    expect(pill.querySelector('[aria-hidden="true"]')?.textContent?.trim()).toBe("✓");
  });

  it("keeps the sidebar for wide screens only, so tablets get the filter sheet", async () => {
    const { container } = await mount(<Jobs />);

    // At 768px the full panel used to stack above the results; both switch at lg now.
    const sidebar = container.querySelector('aside[aria-label="Filters"]')!;
    expect(sidebar.className).toContain("hidden lg:block");
    expect(sidebar.className).not.toMatch(/\bmd:/);

    const trigger = [...container.querySelectorAll("button")].find((b) =>
      (b.textContent ?? "").trim().startsWith("Filters")
    )!;
    expect(trigger.closest(".lg\\:hidden")).not.toBeNull();
  });

  it("tells screen readers how many filters are active on the sheet trigger", async () => {
    const { container } = await mount(<Jobs />);
    await chooseOption(
      container.querySelector("#sidebar-experience") as HTMLSelectElement,
      "senior"
    );

    const trigger = [...container.querySelectorAll("button")].find((b) =>
      (b.textContent ?? "").trim().startsWith("Filters")
    )!;
    // The visual badge is a bare digit; the spoken name carries the meaning.
    expect(trigger.querySelector('span[aria-hidden="true"]')?.textContent).toBe("1");
    expect(trigger.querySelector(".sr-only")?.textContent).toBe(", 1 active");
  });
});
