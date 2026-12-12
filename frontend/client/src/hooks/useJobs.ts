// nairobidevops.org-v2/frontend/client/src/hooks/

import { useState, useEffect, useCallback, useRef } from "react";

// ── Types ─────────────────────────────────────────────────────────────────────

export type LocationType = "africa_remote" | "africa_onsite" | "international_remote";

export type SortOption = "newest" | "closing_soon" | "salary_desc";

export type JobSource = "remotive" | "weworkremotely";

export type RoleType =
  | "DevOps Engineer"
  | "SRE"
  | "Cloud Architect"
  | "Platform Engineering"
  | "Security"
  | "Backend Engineer"
  | "Frontend Engineer"
  | "Sysadmin";

export interface Job {
  id: number;
  title: string;
  company: string;
  company_logo_url: string | null;
  role_type: RoleType | (string & {});
  location_type: LocationType | null;
  location_detail: string | null;
  africa_friendly: boolean;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string;
  salary_period: "monthly" | "annual" | null;
  experience_level: "junior" | "mid" | "senior" | "lead" | "any" | null;
  tags: string[];
  apply_url: string;
  affiliate_apply_url: string | null;
  source: JobSource;
  posted_at: string;
  closes_at: string | null;
  days_remaining: number | null;
  is_featured: boolean;
  description: string;
}

export interface JobFilters {
  /** Full-text search across title, company, and description */
  q: string;
  /** One or more role types e.g. ['DevOps Engineer', 'SRE'] */
  role_type: RoleType[];
  /** One or more location types */
  location_type: LocationType[];
  /** When true, only Africa-friendly roles are returned */
  africa_friendly: boolean;
  /** Sort order for results */
  sort: SortOption;
  /** Current page number (1-indexed) */
  page: number;
  /** Results per page (max 50) */
  per_page: number;
}

interface JobsApiResponse {
  total: number;
  page: number;
  per_page: number;
  total_pages: number;
  last_updated: string | null;
  jobs: Job[];
}

interface UseJobsResult {
  /** Job listings for the current page */
  jobs: Job[];
  /** Total number of matching jobs (across all pages) */
  total: number;
  /** Current page number */
  page: number;
  /** Total number of pages */
  totalPages: number;
  /** ISO timestamp of the last sync run */
  lastUpdated: string | null;
  /** Human-readable "X hours ago" / "Just now" string derived at fetch time */
  lastSync: string;
  /** True while a fetch is in flight */
  isLoading: boolean;
  /** True if the API returned an error or is unreachable */
  isError: boolean;
  /** Navigate to a specific page */
  setPage: (page: number) => void;
  /** Re-run the current request without changing filters or page */
  refetch: () => void;
}

// ── Constants ─────────────────────────────────────────────────────────────────

/** Milliseconds to wait after the last keystroke before firing a search request */
const SEARCH_DEBOUNCE_MS = 300;

// ── Helpers ───────────────────────────────────────────────────────────────────

/**
 * Build the query string from the active filters.
 * Only appends params that have a non-empty value so the URL stays clean.
 */
function buildQueryString(filters: JobFilters): string {
  const params = new URLSearchParams();

  if (filters.q.trim()) {
    params.set("q", filters.q.trim());
  }

  if (filters.role_type.length > 0) {
    params.set("role_type", filters.role_type.join(","));
  }

  if (filters.location_type.length > 0) {
    params.set("location_type", filters.location_type.join(","));
  }

  if (filters.africa_friendly) {
    params.set("africa_friendly", "1");
  }

  if (filters.sort !== "newest") {
    // 'newest' is the API default — no need to send it
    params.set("sort", filters.sort);
  }

  params.set("page", String(filters.page));
  params.set("per_page", String(filters.per_page));

  return params.toString();
}

// ── Hook ──────────────────────────────────────────────────────────────────────

/**
 * Fetches job listings from the PHP API with full filter, sort, and pagination support.
 *
 * Usage:
 * ```tsx
 * const { jobs, total, isLoading, isError, setPage } = useJobs(filters);
 * ```
 *
 * Behaviour:
 * - Search query (`q`) is debounced by 300 ms before fetching
 * - Any filter change other than `page` resets pagination back to page 1
 * - Stale responses are discarded — only the latest request updates state
 * - Returns `isError: true` if the API is unreachable or returns a non-OK status
 */
export function useJobs(filters: JobFilters): UseJobsResult {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(0);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  const [lastSync, setLastSync] = useState<string>("—");
  const [isLoading, setIsLoading] = useState(false);
  const [isError, setIsError] = useState(false);

  // Internal page state — owned by the hook so setPage can trigger a re-fetch
  const [currentPage, setCurrentPage] = useState<number>(filters.page);

  // Sync internal page with the external filters.page only when that value
  // changes. Depending on `currentPage` here would immediately undo setPage(),
  // because the caller's filters.page stays on its old value.
  useEffect(() => {
    setCurrentPage(filters.page);
  }, [filters.page]);

  // Incremented by refetch() to force the fetch effect to re-run
  const [refetchToken, setRefetchToken] = useState(0);

  // Debounced search term — updated after SEARCH_DEBOUNCE_MS of silence
  const [debouncedQ, setDebouncedQ] = useState(filters.q);

  // Track previous filter key / debounced search to reset page during render
  // (avoids the double fetch that effects firing in sequence would cause).
  const prevFilterKeyRef = useRef<string | null>(null);
  const prevDebouncedQRef = useRef<string | null>(null);

  const filterKey = JSON.stringify({
    role_type: filters.role_type,
    location_type: filters.location_type,
    africa_friendly: filters.africa_friendly,
    sort: filters.sort,
    per_page: filters.per_page,
  });
  if (prevFilterKeyRef.current !== null && prevFilterKeyRef.current !== filterKey) {
    setCurrentPage(1);
  }
  prevFilterKeyRef.current = filterKey;

  if (prevDebouncedQRef.current !== null && prevDebouncedQRef.current !== debouncedQ) {
    setCurrentPage(1);
  }
  prevDebouncedQRef.current = debouncedQ;

  // ── Debounce the search query ───────────────────────────────────────────────

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedQ(filters.q);
    }, SEARCH_DEBOUNCE_MS);

    return () => clearTimeout(timer);
  }, [filters.q]);

  // ── Fetch ───────────────────────────────────────────────────────────────────

  useEffect(() => {
    // AbortController lets us cancel a stale in-flight request when a new
    // one starts — prevents race conditions and out-of-order state updates
    const controller = new AbortController();

    const fetchJobs = async () => {
      setIsLoading(true);
      setIsError(false);

      const activeFilters: JobFilters = {
        ...filters,
        q: debouncedQ,
        page: currentPage,
      };

      const queryString = buildQueryString(activeFilters);
      const apiBase = import.meta.env.VITE_API_URL ?? "http://localhost:8000";
      const url = `${apiBase}/?action=jobs&${queryString}`;

      // Track whether this abort came from our own timeout. An abort caused by
      // effect cleanup or a newer request is expected and should stay silent,
      // but a timeout must surface as an error or the loading state never ends.
      let timedOut = false;
      const timeout = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, 15000);

      try {
        const response = await fetch(url, { signal: controller.signal });

        if (!response.ok) {
          throw new Error(`API returned ${response.status}`);
        }

        const data: JobsApiResponse = await response.json();

        if (!Array.isArray(data?.jobs)) {
          throw new Error("API response missing jobs array");
        }

        setJobs(data.jobs);
        setTotal(Number.isFinite(data.total) ? data.total : 0);
        setTotalPages(Number.isFinite(data.total_pages) ? data.total_pages : 0);
        setLastUpdated(typeof data.last_updated === "string" ? data.last_updated : null);

        // Compute the human-readable age here (inside an effect) so that
        // the component never needs to call Date.now() during render.
        if (typeof data.last_updated === "string" && data.last_updated) {
          const fetchedAt = Date.now();
          const hours = Math.floor((fetchedAt - Date.parse(data.last_updated)) / (1000 * 60 * 60));
          setLastSync(hours < 1 ? "Just now" : `${hours}h ago`);
        } else {
          setLastSync("—");
        }

        clearTimeout(timeout);
        setIsLoading(false);
      } catch (err) {
        clearTimeout(timeout);
        // Ignore AbortError — it's expected when a newer request or unmount
        // cancels this one. A timeout abort is not expected, so fall through.
        if (!timedOut && err instanceof Error && err.name === "AbortError") return;

        console.error("[useJobs] fetch failed:", err);
        setIsError(true);
        setJobs([]);
        setTotal(0);
        setTotalPages(0);
        setIsLoading(false);
      }
    };

    // fetchJobs catches every outcome internally, so the promise cannot
    // reject. `void` makes the deliberate non-await explicit.
    void fetchJobs();

    // Cancel the in-flight request when the effect re-runs or the component unmounts
    return () => controller.abort();
  }, [
    debouncedQ,
    filters.role_type,
    filters.location_type,
    filters.africa_friendly,
    filters.sort,
    filters.per_page,
    currentPage,
    refetchToken,
  ]);

  // ── Public page setter ──────────────────────────────────────────────────────

  const setPage = useCallback((page: number) => {
    setCurrentPage(page);
  }, []);

  // Re-run the current request (used by the error-state Retry button)
  const refetch = useCallback(() => {
    setRefetchToken((token) => token + 1);
  }, []);

  // ── Return ──────────────────────────────────────────────────────────────────

  return {
    jobs,
    total,
    page: currentPage,
    totalPages,
    lastUpdated,
    lastSync,
    isLoading,
    isError,
    setPage,
    refetch,
  };
}
