import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useJobs, type UseJobsResult } from "@/hooks/useJobs";
import { DEFAULT_FILTERS } from "@/lib/jobFilters";
import type { JobFilters } from "@/lib/jobsApi";

// No @testing-library/react in this project: it is not a dependency and adding one
// for a single hook is not worth the install. This is the minimal harness that
// still exercises the real hook, its effect and its state transitions in jsdom.
/** React only enables `act()` warnings when this flag is set. */
function enableActEnvironment() {
  const scope = globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT?: boolean };
  scope.IS_REACT_ACT_ENVIRONMENT = true;
}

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

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

/** One request the hook made, held open until the test settles it. */
interface PendingRequest {
  url: string;
  signal: AbortSignal;
  respond: (body: unknown, status?: number) => void;
  fail: (error: Error) => void;
}

/**
 * A `fetch` that behaves like the real one where it matters here: it stays
 * pending until the test answers it, and it rejects with an AbortError when its
 * signal is aborted (unless `ignoreAbort` is set). Every call is recorded in order.
 */
function controllableFetch({ ignoreAbort = false } = {}) {
  const requests: PendingRequest[] = [];
  const mock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const signal = init?.signal;
    if (!signal) throw new Error("useJobs must always pass an abort signal");
    return new Promise<Response>((resolve, reject) => {
      // `ignoreAbort` models the worst case: the abort arrives after the body is
      // already on its way, so the response still resolves.
      if (!ignoreAbort) {
        signal.addEventListener("abort", () => {
          reject(new DOMException("The operation was aborted.", "AbortError"));
        });
      }
      requests.push({
        url: String(input),
        signal,
        respond: (body, status = 200) => {
          resolve({
            ok: status >= 200 && status < 300,
            status,
            json: async () => body,
          } as Response);
        },
        fail: reject,
      });
    });
  });
  vi.stubGlobal("fetch", mock);
  return { mock, requests };
}

function envelopeFor(title: string, page = 1) {
  return { ...envelope, page, jobs: [{ ...job, title }] };
}

function queryOf(request: PendingRequest): URLSearchParams {
  return new URL(request.url, "https://example.test").searchParams;
}

/** Mounts the hook and hands back whatever it returned on the latest render. */
async function mountUseJobs(initial: JobFilters = DEFAULT_FILTERS) {
  const container = document.createElement("div");
  const root: Root = createRoot(container);
  let latest: UseJobsResult | undefined;
  let filters = initial;

  function Probe() {
    latest = useJobs(filters);
    return null;
  }

  await act(async () => {
    root.render(<Probe />);
  });

  return {
    /** Re-render with changed filters, as the page does on every interaction. */
    async setFilters(patch: Partial<JobFilters>) {
      filters = { ...filters, ...patch };
      await act(async () => {
        root.render(<Probe />);
      });
    },
    /** Move fake time forward and let every resulting state update settle. */
    async advance(ms: number) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(ms);
      });
    },
    get current(): UseJobsResult {
      if (!latest) throw new Error("hook never rendered");
      return latest;
    },
    async flush() {
      // Drain the whole fetch → parse → setState chain, not just one microtask.
      await act(async () => {
        await new Promise((done) => setTimeout(done, 0));
      });
    },
    async unmount() {
      await act(async () => {
        root.unmount();
      });
    },
  };
}

describe("useJobs", () => {
  beforeEach(() => {
    enableActEnvironment();
    // The saved-results cache lives in sessionStorage; both are cleared so one
    // test can never hand a stale fallback to the next.
    sessionStorage.clear();
    localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    sessionStorage.clear();
    localStorage.clear();
  });

  it("loads jobs and clears the loading flag", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => envelope }));

    const harness = await mountUseJobs();
    await harness.flush();

    expect(harness.current.jobs).toHaveLength(1);
    expect(harness.current.total).toBe(1);
    expect(harness.current.isLoading).toBe(false);
    expect(harness.current.isFetching).toBe(false);
    expect(harness.current.isError).toBe(false);
    await harness.unmount();
  });

  it("keeps populated results on screen while a refetch is in flight", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, json: async () => envelope })
      .mockReturnValueOnce(deferred<Response>().promise);
    vi.stubGlobal("fetch", fetchMock);

    const harness = await mountUseJobs();
    await harness.flush();
    expect(harness.current.jobs).toHaveLength(1);

    await act(async () => {
      harness.current.refetch();
    });

    // The regression this guards: a background fetch must not blank the list.
    expect(harness.current.isFetching).toBe(true);
    expect(harness.current.isLoading).toBe(false);
    expect(harness.current.jobs).toHaveLength(1);

    await harness.unmount();
  });

  it("reports an error when the API fails and nothing is saved", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: false, status: 500, json: async () => ({}) })
    );

    const harness = await mountUseJobs();
    await harness.flush();

    expect(harness.current.isError).toBe(true);
    expect(harness.current.isLoading).toBe(false);
    expect(harness.current.jobs).toEqual([]);
    expect(errorSpy).toHaveBeenCalled();
    await harness.unmount();
  });

  it("falls back to the saved response and flags it stale on failure", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, json: async () => envelope })
      .mockResolvedValueOnce({ ok: false, status: 503, json: async () => ({}) });
    vi.stubGlobal("fetch", fetchMock);

    const harness = await mountUseJobs();
    await harness.flush();
    expect(harness.current.jobs).toHaveLength(1);

    await act(async () => {
      harness.current.refetch();
    });
    await harness.flush();

    expect(harness.current.isStale).toBe(true);
    expect(harness.current.isError).toBe(false);
    expect(harness.current.jobs).toHaveLength(1);
    expect(errorSpy).toHaveBeenCalled();
    await harness.unmount();
  });
});

describe("useJobs: search debounce", () => {
  beforeEach(() => {
    enableActEnvironment();
    sessionStorage.clear();
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    sessionStorage.clear();
  });

  it("waits 300 ms after the last keystroke and sends one request for the final text", async () => {
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);
    requests[0].respond(envelopeFor("Everything"));
    await harness.advance(0);
    expect(requests).toHaveLength(1);

    for (const q of ["s", "sr", "sre"]) {
      await harness.setFilters({ q });
      await harness.advance(100); // faster than the debounce: each key restarts the wait
    }
    expect(requests).toHaveLength(1);
    // Waiting out a debounce counts as fetching, but the list stays on screen.
    expect(harness.current.isFetching).toBe(true);
    expect(harness.current.isLoading).toBe(false);
    expect(harness.current.jobs[0].title).toBe("Everything");

    await harness.advance(199);
    expect(requests).toHaveLength(1);
    await harness.advance(1); // 300 ms since the last keystroke
    expect(requests).toHaveLength(2);
    expect(queryOf(requests[1]).get("q")).toBe("sre");

    requests[1].respond(envelopeFor("SRE"));
    await harness.advance(0);
    expect(harness.current.jobs[0].title).toBe("SRE");
    expect(harness.current.isFetching).toBe(false);
    await harness.unmount();
  });

  it("does not debounce the other filters", async () => {
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);
    requests[0].respond(envelopeFor("Everything"));
    await harness.advance(0);

    await harness.setFilters({ track: ["security"], page: 1 });
    await harness.advance(0);

    expect(requests).toHaveLength(2);
    expect(queryOf(requests[1]).get("track")).toBe("security");
    await harness.unmount();
  });

  it("treats surrounding whitespace as no change, so it sends nothing", async () => {
    const { requests } = controllableFetch();
    const harness = await mountUseJobs({ ...DEFAULT_FILTERS, q: "sre" });
    await harness.advance(0);
    requests[0].respond(envelopeFor("SRE"));
    await harness.advance(0);

    await harness.setFilters({ q: "  sre " });
    await harness.advance(1000);

    expect(requests).toHaveLength(1);
    expect(harness.current.isFetching).toBe(false);
    await harness.unmount();
  });
});

describe("useJobs: a newer request replaces an older one", () => {
  beforeEach(() => {
    enableActEnvironment();
    sessionStorage.clear();
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    sessionStorage.clear();
  });

  it("aborts the older request and never shows its late response", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch({ ignoreAbort: true });
    const harness = await mountUseJobs();
    await harness.advance(0);
    const [first] = requests;

    await harness.setFilters({ page: 2 });
    await harness.advance(0);
    const second = requests[1];
    expect(first.signal.aborted).toBe(true);
    expect(second.signal.aborted).toBe(false);

    second.respond(envelopeFor("Page two", 2));
    await harness.advance(0);
    expect(harness.current.jobs[0].title).toBe("Page two");

    // The older response still arrives, after the newer one. It must change nothing.
    first.respond(envelopeFor("Page one, late"));
    await harness.advance(0);

    expect(harness.current.jobs[0].title).toBe("Page two");
    expect(harness.current.page).toBe(2);
    expect(harness.current.isError).toBe(false);
    expect(harness.current.isFetching).toBe(false);
    // Being replaced is not a failure: nothing is logged and nothing is flagged.
    expect(errorSpy).not.toHaveBeenCalled();
    await harness.unmount();
  });

  it("stays in the fetching state while the newer request is still open", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);

    await harness.setFilters({ page: 2 });
    await harness.advance(0);

    // The older request has been rejected by its abort; that must not end the
    // loading state or raise an error while its replacement is in flight.
    expect(requests).toHaveLength(2);
    expect(harness.current.isFetching).toBe(true);
    expect(harness.current.isLoading).toBe(true);
    expect(harness.current.isError).toBe(false);
    await harness.unmount();
  });

  it("ignores a late failure from the replaced request", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch({ ignoreAbort: true });
    const harness = await mountUseJobs();
    await harness.advance(0);
    await harness.setFilters({ page: 2 });
    await harness.advance(0);
    requests[1].respond(envelopeFor("Page two", 2));
    await harness.advance(0);

    requests[0].respond({}, 503);
    await harness.advance(0);

    expect(harness.current.isError).toBe(false);
    expect(harness.current.isStale).toBe(false);
    expect(harness.current.jobs[0].title).toBe("Page two");
    expect(errorSpy).not.toHaveBeenCalled();
    await harness.unmount();
  });

  it("does not save the replaced request's response as a fallback", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch({ ignoreAbort: true });
    const harness = await mountUseJobs();
    await harness.advance(0);
    await harness.setFilters({ page: 2 });
    await harness.advance(0);

    requests[0].respond(envelopeFor("Page one, late"));
    requests[1].respond(envelopeFor("Page two", 2));
    await harness.advance(0);

    const saved = Object.keys(sessionStorage).filter((key) => key.includes("page="));
    expect(saved).toHaveLength(1);
    expect(saved[0]).toContain("page=2");
    await harness.unmount();
  });

  it("aborts the request in flight when the page unmounts", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);

    await harness.unmount();
    await vi.advanceTimersByTimeAsync(20_000); // past the timeout: its timer must be gone

    expect(requests[0].signal.aborted).toBe(true);
    expect(errorSpy).not.toHaveBeenCalled();
  });
});

describe("useJobs: refetch", () => {
  beforeEach(() => {
    enableActEnvironment();
    sessionStorage.clear();
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    sessionStorage.clear();
  });

  it("sends a second request for the same query and shows what comes back", async () => {
    const { mock, requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);
    requests[0].respond(envelopeFor("Before"));
    await harness.advance(0);

    await act(async () => {
      harness.current.refetch();
    });
    await harness.advance(0);

    expect(mock).toHaveBeenCalledTimes(2);
    expect(requests[1].url).toBe(requests[0].url); // same page, same filters
    requests[1].respond(envelopeFor("After"));
    await harness.advance(0);
    expect(harness.current.jobs[0].title).toBe("After");
    await harness.unmount();
  });

  it("recovers from an error when the retry succeeds", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);
    requests[0].respond({}, 503);
    await harness.advance(0);
    expect(harness.current.isError).toBe(true);

    await act(async () => {
      harness.current.refetch();
    });
    await harness.advance(0);
    requests[1].respond(envelopeFor("Back"));
    await harness.advance(0);

    expect(harness.current.isError).toBe(false);
    expect(harness.current.isStale).toBe(false);
    expect(harness.current.jobs[0].title).toBe("Back");
    await harness.unmount();
  });

  it("refetches every time it is asked, even on page 1 with nothing changed", async () => {
    const { mock, requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);
    requests[0].respond(envelopeFor("Before"));
    await harness.advance(0);

    for (let attempt = 1; attempt <= 3; attempt += 1) {
      await act(async () => {
        harness.current.refetch();
      });
      await harness.advance(0);
      requests[attempt].respond(envelopeFor(`Attempt ${attempt}`));
      await harness.advance(0);
    }

    expect(mock).toHaveBeenCalledTimes(4);
    expect(harness.current.jobs[0].title).toBe("Attempt 3");
    await harness.unmount();
  });
});

describe("useJobs: failures are never an empty result", () => {
  beforeEach(() => {
    enableActEnvironment();
    sessionStorage.clear();
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    sessionStorage.clear();
  });

  it.each([
    { name: "a 503", settle: (r: PendingRequest) => r.respond({}, 503) },
    { name: "a 500", settle: (r: PendingRequest) => r.respond({}, 500) },
    { name: "a network error", settle: (r: PendingRequest) => r.fail(new TypeError("offline")) },
    { name: "a malformed body", settle: (r: PendingRequest) => r.respond({ nope: true }) },
  ])("flags $name with nothing saved as an error", async ({ settle }) => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);

    settle(requests[0]);
    await harness.advance(0);

    // `jobs` is empty, and the only thing separating this from "no roles
    // match" is isError. The page keys its error state off exactly this.
    expect(harness.current.isError).toBe(true);
    expect(harness.current.isStale).toBe(false);
    expect(harness.current.isLoading).toBe(false);
    expect(harness.current.isFetching).toBe(false);
    expect(harness.current.jobs).toEqual([]);
    await harness.unmount();
  });

  it("shows the saved response for the same query when a 503 follows", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);
    requests[0].respond(envelopeFor("Saved earlier"));
    await harness.advance(0);

    await act(async () => {
      harness.current.refetch();
    });
    await harness.advance(0);
    requests[1].respond({}, 503);
    await harness.advance(0);

    expect(harness.current.isStale).toBe(true);
    expect(harness.current.isError).toBe(false);
    expect(harness.current.jobs[0].title).toBe("Saved earlier");
    await harness.unmount();
  });

  it("still has the saved response after the page is left and opened again", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const before = await mountUseJobs();
    await before.advance(0);
    requests[0].respond(envelopeFor("Saved before leaving"));
    await before.advance(0);
    await before.unmount();

    // A fresh mount has no state of its own: only what was saved can come back.
    const after = await mountUseJobs();
    await after.advance(0);
    expect(after.current.jobs).toEqual([]);
    requests[1].respond({}, 503);
    await after.advance(0);

    expect(after.current.isStale).toBe(true);
    expect(after.current.isError).toBe(false);
    expect(after.current.jobs[0].title).toBe("Saved before leaving");
    await after.unmount();
  });

  it("never shows one query's saved results for a different query", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);
    requests[0].respond(envelopeFor("All tracks"));
    await harness.advance(0);

    await harness.setFilters({ track: ["security"] });
    await harness.advance(0);
    requests[1].respond({}, 503);
    await harness.advance(0);

    // Showing "All tracks" under a Security filter would be a wrong answer.
    expect(harness.current.isError).toBe(true);
    expect(harness.current.isStale).toBe(false);
    expect(harness.current.jobs).toEqual([]);
    await harness.unmount();
  });

  it("stops using a saved response once it is older than 10 minutes", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);
    requests[0].respond(envelopeFor("Saved earlier"));
    await harness.advance(0);

    await harness.advance(10 * 60 * 1000 + 1);
    await act(async () => {
      harness.current.refetch();
    });
    await harness.advance(0);
    requests[1].respond({}, 503);
    await harness.advance(0);

    expect(harness.current.isError).toBe(true);
    expect(harness.current.isStale).toBe(false);
    await harness.unmount();
  });
});

describe("useJobs: 15-second timeout", () => {
  beforeEach(() => {
    enableActEnvironment();
    sessionStorage.clear();
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    sessionStorage.clear();
  });

  it("gives up at 15 seconds and reports an error when nothing is saved", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);

    await harness.advance(14_999);
    expect(requests[0].signal.aborted).toBe(false);
    expect(harness.current.isLoading).toBe(true);
    expect(harness.current.isError).toBe(false);

    await harness.advance(1);
    expect(requests[0].signal.aborted).toBe(true);
    // A timeout is a failure the user must see, unlike an abort caused by a
    // newer request, which is dropped silently.
    expect(harness.current.isError).toBe(true);
    expect(harness.current.isLoading).toBe(false);
    expect(harness.current.isFetching).toBe(false);
    expect(errorSpy).toHaveBeenCalled();
    await harness.unmount();
  });

  it("falls back to saved results when a refresh times out", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);
    requests[0].respond(envelopeFor("Saved earlier"));
    await harness.advance(0);

    await act(async () => {
      harness.current.refetch();
    });
    await harness.advance(15_000);

    expect(requests[1].signal.aborted).toBe(true);
    expect(harness.current.isStale).toBe(true);
    expect(harness.current.isError).toBe(false);
    expect(harness.current.jobs[0].title).toBe("Saved earlier");
    await harness.unmount();
  });

  it("starts a fresh 15 seconds for each request", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(10_000);

    await harness.setFilters({ page: 2 });
    await harness.advance(10_000); // 20 s since mount, 10 s into the second request

    expect(requests[1].signal.aborted).toBe(false);
    expect(harness.current.isError).toBe(false);
    await harness.advance(5_000);
    expect(requests[1].signal.aborted).toBe(true);
    expect(harness.current.isError).toBe(true);
    await harness.unmount();
  });

  it("does not time out a request that already answered", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { requests } = controllableFetch();
    const harness = await mountUseJobs();
    await harness.advance(0);
    requests[0].respond(envelopeFor("In time"));
    await harness.advance(0);

    await harness.advance(60_000);

    // The timer was cleared, not just ignored: the finished request is never aborted.
    expect(requests[0].signal.aborted).toBe(false);
    expect(harness.current.isError).toBe(false);
    expect(harness.current.jobs[0].title).toBe("In time");
    expect(errorSpy).not.toHaveBeenCalled();
    await harness.unmount();
  });
});
