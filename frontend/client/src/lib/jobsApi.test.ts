import { afterEach, describe, expect, it, vi } from "vitest";

import { DEFAULT_FILTERS, isAfricaFriendly, toggleIn } from "@/lib/jobFilters";
import {
  API_BASE,
  ApiError,
  SAVED_RESULTS_TTL_MS,
  buildQueryString,
  fetchJobs,
  loadSavedResults,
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
