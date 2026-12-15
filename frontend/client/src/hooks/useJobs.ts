// frontend/client/src/hooks/useJobs.ts

import { useEffect, useMemo, useState } from "react";

import {
  buildQueryString,
  fetchJobs,
  loadSavedResults,
  saveResults,
  type Job,
  type JobFilters,
  type JobsFacets,
  type JobsResponse,
  type JobsStats,
  type SourceStatus,
} from "@/lib/jobsApi";

// Re-exported so existing imports from "@/hooks/useJobs" keep working.
export type {
  Eligibility,
  Job,
  JobFilters,
  LocationType,
  RoleType,
  SortOption,
  Track,
} from "@/lib/jobsApi";

// ── Constants ─────────────────────────────────────────────────────────────────

/** Milliseconds to wait after the last keystroke before searching */
const SEARCH_DEBOUNCE_MS = 300;

/** A request slower than this is treated as a failure */
const REQUEST_TIMEOUT_MS = 15_000;

const EMPTY_STATS: JobsStats = { open_count: 0, closing_this_week: 0, last_synced_at: null };

export interface UseJobsResult {
  jobs: Job[];
  total: number;
  page: number;
  totalPages: number;
  stats: JobsStats;
  facets: JobsFacets;
  sourceStatus: SourceStatus[];
  /**
   * True only when there is nothing to show yet (first load, or after a failure
   * that left no saved results). Results stay on screen while they refresh, so
   * this never blanks out a populated list.
   */
  isLoading: boolean;
  /** True while a request is in flight or a search is waiting out its debounce. */
  isFetching: boolean;
  /** True when the API failed and there is nothing saved to show instead */
  isError: boolean;
  /** True when the API failed and `jobs` are saved results from the last 10 minutes */
  isStale: boolean;
  /** Re-run the current request. Always performs a real fetch. */
  refetch: () => void;
}

function useDebounced<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}

/**
 * Fetches job listings from the Django API (`/job/api/jobs`).
 *
 * - `filters.page` is owned by the caller: change it through your filter state.
 *   Callers reset it to 1 whenever another filter changes.
 * - Only the search text is debounced; every other filter fetches immediately.
 * - A newer request cancels the older one, so stale responses never land.
 * - On a 5xx, network failure or timeout, the last good response for the *same*
 *   query (kept for 10 minutes) is returned with `isStale: true`. Without one,
 *   `isError` is true. A failure is never reported as an empty result.
 */
export function useJobs(filters: JobFilters): UseJobsResult {
  const trimmedQ = filters.q.trim();
  const debouncedQ = useDebounced(trimmedQ, SEARCH_DEBOUNCE_MS);
  const isWaitingForSearch = trimmedQ !== debouncedQ;

  const [data, setData] = useState<JobsResponse | null>(null);
  const [isFetching, setIsFetching] = useState(true);
  const [isError, setIsError] = useState(false);
  const [isStale, setIsStale] = useState(false);
  const [refetchToken, setRefetchToken] = useState(0);

  const queryString = useMemo(
    () => buildQueryString({ ...filters, q: debouncedQ }),
    [filters, debouncedQ]
  );

  useEffect(() => {
    if (isWaitingForSearch) return;

    const controller = new AbortController();
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, REQUEST_TIMEOUT_MS);
    // An abort we did not cause by timeout means a newer request replaced this one
    const isSuperseded = () => controller.signal.aborted && !timedOut;

    setIsFetching(true);

    const run = async () => {
      try {
        const result = await fetchJobs(queryString, controller.signal);
        if (isSuperseded()) return;
        setData(result);
        setIsError(false);
        setIsStale(false);
        saveResults(queryString, result);
      } catch (err) {
        if (isSuperseded()) return;
        console.error("[useJobs] fetch failed:", err);
        const saved = loadSavedResults(queryString);
        setData(saved);
        setIsStale(saved !== null);
        setIsError(saved === null);
      } finally {
        clearTimeout(timer);
        if (!isSuperseded()) setIsFetching(false);
      }
    };
    void run();

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [queryString, isWaitingForSearch, refetchToken]);

  return {
    jobs: data?.jobs ?? [],
    total: data?.total ?? 0,
    page: data?.page ?? filters.page,
    totalPages: data?.total_pages ?? 0,
    stats: data?.stats ?? EMPTY_STATS,
    facets: data?.facets ?? {},
    sourceStatus: data?.source_status ?? [],
    // Skeletons only when there is genuinely nothing to show yet. A background
    // refetch (filter/pagination change, manual retry) keeps the current results
    // on screen instead of flickering back to placeholders.
    isLoading: (isFetching || isWaitingForSearch) && data === null,
    isFetching: isFetching || isWaitingForSearch,
    isError,
    isStale,
    refetch: () => setRefetchToken((token) => token + 1),
  };
}
