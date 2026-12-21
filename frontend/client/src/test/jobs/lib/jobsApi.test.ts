import { afterEach, describe, expect, it, vi } from "vitest";

import { DEFAULT_FILTERS, isAfricaFriendly, toggleIn } from "@/lib/jobFilters";
import {
  API_BASE,
  ApiError,
  type JobFilters,
  SAVED_RESULTS_TTL_MS,
  buildQueryString,
  fetchJobs,
  loadSavedResults,
  normalizeFilters,
  parseJobsResponse,
  resolveApiBase,
  saveResults,
} from "@/lib/jobsApi";

const job = {
  id: 1,
  slug: "a-1",
  page_path: "/job/a-1",
  apply_path: "/job/out/1",
  title: "SRE",
  company: "Acme",
  tags: [],
};

const envelope = { jobs: [job], page: 1, per_page: 20, total: 1, total_pages: 1 };

function memoryStorage() {
  const map = new Map<string, string>();
  return {
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => void map.set(k, v),
  };
}

describe("buildQueryString", () => {
  it("sends only page and per_page for default filters", () => {
    expect(buildQueryString(DEFAULT_FILTERS)).toBe("page=1&per_page=20");
  });

  it("joins arrays, trims q and omits the default sort", () => {
    const qs = buildQueryString({
      ...DEFAULT_FILTERS,
      q: "  kubernetes ",
      track: ["core", "security"],
      eligibility: ["africa_based"],
      sort: "closing_soon",
      page: 3,
    });
    const params = new URLSearchParams(qs);
    expect(params.get("q")).toBe("kubernetes");
    expect(params.get("track")).toBe("core,security");
    expect(params.get("eligibility")).toBe("africa_based");
    expect(params.get("sort")).toBe("closing_soon");
    expect(params.get("page")).toBe("3");
  });

  it("sends experience, posted_within and relevance with the exact param names", () => {
    const qs = buildQueryString({
      ...DEFAULT_FILTERS,
      q: "sre",
      experience: "senior",
      posted_within: "7d",
      sort: "relevance",
    });
    const params = new URLSearchParams(qs);
    expect(params.get("experience")).toBe("senior");
    expect(params.get("posted_within")).toBe("7d");
    expect(params.get("sort")).toBe("relevance");
    expect(params.has("experience")).toBe(true);
    expect(params.has("posted_within")).toBe(true);
  });

  it("omits empty experience and posted_within", () => {
    const qs = buildQueryString({ ...DEFAULT_FILTERS, experience: "", posted_within: "" });
    expect(qs).toBe("page=1&per_page=20");
  });

  it("sends the unspecified experience value through unchanged", () => {
    const qs = buildQueryString({ ...DEFAULT_FILTERS, experience: "unspecified" });
    expect(new URLSearchParams(qs).get("experience")).toBe("unspecified");
  });

  it("clamps role_type to the API's 10-value cap", () => {
    const roles = Array.from({ length: 13 }, (_, i) => `Role ${i + 1}`);
    const qs = buildQueryString({ ...DEFAULT_FILTERS, role_type: roles });
    expect(new URLSearchParams(qs).get("role_type")).toBe(roles.slice(0, 10).join(","));
  });
});

describe("normalizeFilters", () => {
  it("keeps valid values and defaults invalid or missing ones", () => {
    const normalized = normalizeFilters({
      ...DEFAULT_FILTERS,
      q: "k8s",
      experience: "lead",
      posted_within: "24h",
      sort: "relevance",
    });
    expect(normalized).toMatchObject({
      q: "k8s",
      experience: "lead",
      posted_within: "24h",
      sort: "relevance",
    });

    const invalid = normalizeFilters({
      ...DEFAULT_FILTERS,
      experience: "principal" as never,
      posted_within: "1y" as never,
      sort: "random" as never,
    });
    expect(invalid).toMatchObject({ experience: "", posted_within: "", sort: "newest" });
  });

  it("defaults omitted or undefined experience, posted_within and sort", () => {
    const omitted: Partial<JobFilters> = { ...DEFAULT_FILTERS };
    delete omitted.experience;
    delete omitted.posted_within;
    delete omitted.sort;

    expect(normalizeFilters(omitted as JobFilters)).toMatchObject({
      experience: "",
      posted_within: "",
      sort: "newest",
    });

    const undefinedValues = {
      ...DEFAULT_FILTERS,
      experience: undefined,
      posted_within: undefined,
      sort: undefined,
    } as unknown as JobFilters;
    expect(normalizeFilters(undefinedValues)).toMatchObject({
      experience: "",
      posted_within: "",
      sort: "newest",
    });

    // The request carries none of the three when they were absent/undefined.
    const params = new URLSearchParams(buildQueryString(undefinedValues));
    expect(params.has("experience")).toBe(false);
    expect(params.has("posted_within")).toBe(false);
    expect(params.has("sort")).toBe(false);
  });
});

describe("resolveApiBase", () => {
  it("defaults to the same-origin API root when unset or blank", () => {
    expect(resolveApiBase(undefined)).toBe("/job/api");
    expect(resolveApiBase("")).toBe("/job/api");
    expect(resolveApiBase("   ")).toBe("/job/api");
  });

  it("keeps an explicit API root and strips trailing slashes", () => {
    expect(resolveApiBase("https://nairobidevops.org/job/api")).toBe(
      "https://nairobidevops.org/job/api"
    );
    expect(resolveApiBase("https://staging.nairobidevops.org/job/api//")).toBe(
      "https://staging.nairobidevops.org/job/api"
    );
  });

  it("is what the module actually requests from", () => {
    expect(API_BASE).toBe("/job/api");
  });
});

describe("fetchJobs", () => {
  const fetchMock = vi.fn();

  function stubFetch(response: Partial<Response> & { json?: () => Promise<unknown> }) {
    fetchMock.mockResolvedValueOnce(response);
    vi.stubGlobal("fetch", fetchMock);
  }

  afterEach(() => {
    vi.unstubAllGlobals();
    fetchMock.mockReset();
  });

  it("calls the API root + /jobs with the query string and Accept header", async () => {
    stubFetch({ ok: true, status: 200, json: async () => envelope });

    const result = await fetchJobs("page=1&per_page=20");

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe("/job/api/jobs?page=1&per_page=20");
    expect(fetchMock.mock.calls[0][1]).toMatchObject({
      headers: { Accept: "application/json" },
    });
    expect(result.jobs).toHaveLength(1);
  });

  it("throws an ApiError carrying the status and the URL on a non-2xx response", async () => {
    stubFetch({ ok: false, status: 404, json: async () => ({}) });

    const error = await fetchJobs("page=1").catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 404 });
    expect((error as Error).message).toContain("/job/api/jobs?page=1");
  });

  it("throws when the body is not a valid envelope", async () => {
    stubFetch({ ok: true, status: 200, json: async () => ({ error: "boom" }) });
    await expect(fetchJobs("page=1")).rejects.toThrow(/missing the jobs array/);
  });

  it("issues a plain GET with no body and does not send credentials", async () => {
    stubFetch({ ok: true, status: 200, json: async () => envelope });

    await fetchJobs("page=1");

    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.method).toBeUndefined();
    expect(init.body).toBeUndefined();
    expect(init.credentials).toBeUndefined();
    expect(Object.keys(init).sort()).toEqual(["headers", "signal"]);
  });

  it("passes the abort signal straight through", async () => {
    stubFetch({ ok: true, status: 200, json: async () => envelope });
    const controller = new AbortController();

    await fetchJobs("page=1", controller.signal);

    expect((fetchMock.mock.calls[0][1] as RequestInit).signal).toBe(controller.signal);
  });

  it.each([400, 401, 403, 404, 429, 500, 502, 503])(
    "surfaces HTTP %i as an ApiError without parsing the body",
    async (status) => {
      const json = vi.fn();
      stubFetch({ ok: false, status, json });

      const error = (await fetchJobs("page=1").catch((e: unknown) => e)) as ApiError;

      expect(error).toBeInstanceOf(ApiError);
      expect(error.name).toBe("ApiError");
      expect(error.status).toBe(status);
      expect(error.message).toContain(String(status));
      // A non-2xx body is never read, so an HTML error page cannot break parsing.
      expect(json).not.toHaveBeenCalled();
    }
  );

  it("propagates a non-JSON response body as a parse failure", async () => {
    stubFetch({
      ok: true,
      status: 200,
      json: async () => {
        throw new SyntaxError("Unexpected token '<'");
      },
    });

    await expect(fetchJobs("page=1")).rejects.toBeInstanceOf(SyntaxError);
  });

  it("rejects an envelope that is missing pagination fields", async () => {
    stubFetch({ ok: true, status: 200, json: async () => ({ jobs: [] }) });
    await expect(fetchJobs("page=1")).rejects.toThrow(/missing pagination fields/);
  });
});

describe("API base configuration", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.resetModules();
  });

  // `API_BASE` is captured at module load, so the only honest way to prove the
  // env var is honoured is to re-import the module in a fresh registry.
  it("builds the URL from VITE_API_URL, stripping trailing slashes", async () => {
    vi.stubEnv("VITE_API_URL", "https://nairobidevops.org/job/api//");
    vi.resetModules();
    const fetchMock = vi
      .fn()
      .mockResolvedValue({ ok: true, status: 200, json: async () => envelope });
    vi.stubGlobal("fetch", fetchMock);

    const fresh = await import("@/lib/jobsApi");
    await fresh.fetchJobs("page=1&per_page=20");

    expect(fresh.API_BASE).toBe("https://nairobidevops.org/job/api");
    expect(fetchMock.mock.calls[0][0]).toBe(
      "https://nairobidevops.org/job/api/jobs?page=1&per_page=20"
    );
    // The regression that started this review: a duplicated path prefix.
    expect(fetchMock.mock.calls[0][0]).not.toContain("/job/api/job/api");
    expect(fetchMock.mock.calls[0][0]).not.toContain("//jobs");
  });

  it("falls back to the same-origin root when the env var is blank", async () => {
    vi.stubEnv("VITE_API_URL", "   ");
    vi.resetModules();

    const fresh = await import("@/lib/jobsApi");

    expect(fresh.API_BASE).toBe("/job/api");
  });
});

describe("parseJobsResponse", () => {
  it("accepts a valid envelope and fills defaults", () => {
    const parsed = parseJobsResponse(envelope);
    expect(parsed.jobs).toHaveLength(1);
    expect(parsed.stats).toEqual({ open_count: 1, closing_this_week: 0, last_synced_at: null });
    expect(parsed.source_status).toEqual([]);
  });

  it("drops malformed jobs without failing the page", () => {
    const parsed = parseJobsResponse({ ...envelope, jobs: [job, { id: "x" }, null] });
    expect(parsed.jobs).toHaveLength(1);
  });

  it("throws on a broken envelope so the error path runs, not an empty list", () => {
    expect(() => parseJobsResponse({ error: "boom" })).toThrow();
    expect(() => parseJobsResponse({ jobs: [] })).toThrow();
    expect(() => parseJobsResponse(null)).toThrow();
  });

  it("falls back to the safest label for unknown enum values", () => {
    const parsed = parseJobsResponse({
      ...envelope,
      jobs: [
        {
          ...job,
          track: "not-a-track",
          eligibility: "everyone",
          location_type: "moon",
          salary_period: "weekly",
        },
      ],
    });

    expect(parsed.jobs[0].track).toBe("core");
    expect(parsed.jobs[0].eligibility).toBe("unclear");
    expect(parsed.jobs[0].location_type).toBeNull();
    expect(parsed.jobs[0].salary_period).toBeNull();
  });

  it("only accepts true for boolean fields and finite numbers for money", () => {
    const parsed = parseJobsResponse({
      ...envelope,
      jobs: [
        {
          ...job,
          is_affiliate: "yes",
          verified: 1,
          is_featured: null,
          salary_min: "1000",
          salary_max: Number.POSITIVE_INFINITY,
          days_remaining: Number.NaN,
        },
      ],
    });

    expect(parsed.jobs[0]).toMatchObject({
      is_affiliate: false,
      verified: false,
      is_featured: false,
      salary_min: null,
      salary_max: null,
      days_remaining: null,
    });
  });

  it("keeps only string tags and never crashes on junk", () => {
    const parsed = parseJobsResponse({
      ...envelope,
      jobs: [{ ...job, tags: ["kubernetes", 42, null, { a: 1 }, "aws"] }],
    });
    expect(parsed.jobs[0].tags).toEqual(["kubernetes", "aws"]);
  });

  it("normalises experience_level to a string when present", () => {
    const withLevel = parseJobsResponse({
      ...envelope,
      jobs: [{ ...job, experience_level: "senior" }],
    });
    const withJunk = parseJobsResponse({
      ...envelope,
      jobs: [{ ...job, experience_level: 42 }],
    });
    expect(withLevel.jobs[0].experience_level).toBe("senior");
    expect(withJunk.jobs[0].experience_level).toBeUndefined();
  });

  it("drops source entries that cannot be named and defaults facets to an object", () => {
    const parsed = parseJobsResponse({
      ...envelope,
      facets: "nope",
      source_status: [
        { slug: "r", name: "Remotive", status: "ok", last_success_at: null },
        { slug: "x", status: "down" },
        { name: "Broken" },
        null,
      ],
    });

    expect(parsed.facets).toEqual({});
    expect(parsed.source_status).toEqual([
      { slug: "r", name: "Remotive", status: "ok", last_success_at: null },
    ]);
  });

  it("derives page/per_page/stats defaults from what the payload provides", () => {
    const parsed = parseJobsResponse({
      ...envelope,
      page: undefined,
      per_page: undefined,
      stats: {},
    });

    expect(parsed.page).toBe(1);
    expect(parsed.per_page).toBe(1);
    expect(parsed.stats).toEqual({ open_count: 1, closing_this_week: 0, last_synced_at: null });
  });
});

describe("saved results", () => {
  it("round-trips within the TTL and expires after it", () => {
    const storage = memoryStorage();
    const data = parseJobsResponse(envelope);
    saveResults("page=1", data, storage, 1_000);
    expect(loadSavedResults("page=1", storage, 1_000 + SAVED_RESULTS_TTL_MS)).not.toBeNull();
    expect(loadSavedResults("page=1", storage, 1_001 + SAVED_RESULTS_TTL_MS)).toBeNull();
  });

  it("is keyed by query, so another query never gets this one's results", () => {
    const storage = memoryStorage();
    saveResults("page=1", parseJobsResponse(envelope), storage, 0);
    expect(loadSavedResults("page=2", storage, 1)).toBeNull();
  });

  it("survives missing, corrupt or throwing storage", () => {
    expect(loadSavedResults("q", null)).toBeNull();
    const corrupt = { getItem: () => "{not json", setItem: () => undefined };
    expect(loadSavedResults("q", corrupt)).toBeNull();
    const throwing = {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("quota");
      },
    };
    expect(() => saveResults("q", parseJobsResponse(envelope), throwing)).not.toThrow();
    expect(loadSavedResults("q", throwing)).toBeNull();
  });
});

describe("filter helpers", () => {
  it("toggleIn adds, removes and never mutates", () => {
    const list = ["a"] as const;
    expect(toggleIn(list, "b")).toEqual(["a", "b"]);
    expect(toggleIn(list, "a")).toEqual([]);
    expect(list).toEqual(["a"]);
  });

  it("isAfricaFriendly is true only for exactly Africa-based plus Open worldwide", () => {
    expect(
      isAfricaFriendly({ ...DEFAULT_FILTERS, eligibility: ["open_worldwide", "africa_based"] })
    ).toBe(true);
    expect(isAfricaFriendly({ ...DEFAULT_FILTERS, eligibility: ["africa_based"] })).toBe(false);
    expect(isAfricaFriendly(DEFAULT_FILTERS)).toBe(false);
  });
});
