import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useJobs, type UseJobsResult } from "@/hooks/useJobs";
import { DEFAULT_FILTERS } from "@/lib/jobFilters";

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

/** Mounts the hook and hands back whatever it returned on the latest render. */
async function mountUseJobs() {
  const container = document.createElement("div");
  const root: Root = createRoot(container);
  let latest: UseJobsResult | undefined;

  function Probe() {
    latest = useJobs(DEFAULT_FILTERS);
    return null;
  }

  await act(async () => {
    root.render(<Probe />);
  });

  return {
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
