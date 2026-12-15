// frontend/client/src/lib/jobsApi.ts
//
// Types, request building, response validation and the saved-results cache for the
// Django job API. Contract: docs/jobs-api-contract.md. No React in this file.

// ── Types ─────────────────────────────────────────────────────────────────────

export type LocationType = "africa_remote" | "africa_onsite" | "international_remote";

export type SortOption = "newest" | "closing_soon" | "salary_desc";

export type Track = "core" | "security" | "software" | "data_ai" | "product" | "qa";

export type Eligibility = "africa_based" | "open_worldwide" | "unclear" | "restricted";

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
  slug: string;
  /** Server-rendered job page, e.g. /job/senior-devops-engineer-1 */
  page_path: string;
  /** Tracked redirect to the original posting, e.g. /job/out/1 */
  apply_path: string;
  /** True when the redirect carries an affiliate link (must be disclosed) */
  is_affiliate: boolean;
  title: string;
  company: string;
  role_type: RoleType | (string & {});
  track: Track;
  location_type: LocationType | null;
  location_detail: string | null;
  eligibility: Eligibility;
  /** The matched phrase and field behind the eligibility label */
  eligibility_evidence: string | null;
  /** Human-verified badge, set only by an admin or employer declaration */
  verified: boolean;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  salary_period: "monthly" | "annual" | null;
  tags: string[];
  /** Display name of the source, e.g. "Remotive" */
  source: string;
  posted_at: string;
  closes_at: string | null;
  days_remaining: number | null;
  is_featured: boolean;
}

export interface JobFilters {
  /** Full-text search across title, company and tags (max 100 characters) */
  q: string;
  track: Track[];
  role_type: RoleType[];
  location_type: LocationType[];
  /** Empty means the API default: Africa-based, Open worldwide and Unclear (Restricted hidden) */
  eligibility: Eligibility[];
  sort: SortOption;
  /** 1-indexed. Owned by the caller; the hook never changes it. */
  page: number;
  /** The API caps this at 50 */
  per_page: number;
}

export interface JobsStats {
  open_count: number;
  closing_this_week: number;
  last_synced_at: string | null;
}

export type JobsFacets = Partial<
  Record<"track" | "eligibility" | "location_type" | "role_type", Record<string, number>>
>;

export interface SourceStatus {
  slug: string;
  name: string;
  status: "ok" | "degraded" | "down";
  last_success_at: string | null;
}

export interface JobsResponse {
  jobs: Job[];
  page: number;
  per_page: number;
  total: number;
  total_pages: number;
  stats: JobsStats;
  facets: JobsFacets;
  source_status: SourceStatus[];
}

// ── Request ───────────────────────────────────────────────────────────────────

/** Same-origin in every environment: the Vite proxy locally, Apache on the server. */
export const API_BASE = (import.meta.env.VITE_API_URL ?? "/job/api").replace(/\/+$/, "");

/** Only params with a value are sent, and the array order is stable so it can key a cache. */
export function buildQueryString(filters: JobFilters): string {
  const params = new URLSearchParams();
  const q = filters.q.trim();
  if (q) params.set("q", q);
  if (filters.track.length > 0) params.set("track", filters.track.join(","));
  if (filters.role_type.length > 0) params.set("role_type", filters.role_type.join(","));
  if (filters.location_type.length > 0) {
    params.set("location_type", filters.location_type.join(","));
  }
  if (filters.eligibility.length > 0) params.set("eligibility", filters.eligibility.join(","));
  if (filters.sort !== "newest") params.set("sort", filters.sort);
  params.set("page", String(filters.page));
  params.set("per_page", String(filters.per_page));
  return params.toString();
}

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export async function fetchJobs(queryString: string, signal?: AbortSignal): Promise<JobsResponse> {
  const response = await fetch(`${API_BASE}/jobs?${queryString}`, {
    signal,
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw new ApiError(response.status, `Jobs API returned ${response.status}`);
  }
  return parseJobsResponse(await response.json());
}

// ── Response validation ───────────────────────────────────────────────────────

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isJob(value: unknown): value is Job {
  return (
    isRecord(value) &&
    typeof value.id === "number" &&
    typeof value.title === "string" &&
    typeof value.company === "string" &&
    typeof value.page_path === "string" &&
    typeof value.apply_path === "string" &&
    Array.isArray(value.tags)
  );
}

/**
 * Validate the response shape instead of trusting it. A malformed job is dropped
 * (never fails the page); a malformed envelope throws so the caller shows the
 * error or saved-results path rather than an empty list.
 */
export function parseJobsResponse(data: unknown): JobsResponse {
  if (!isRecord(data) || !Array.isArray(data.jobs)) {
    throw new Error("Jobs API response is missing the jobs array");
  }
  if (typeof data.total !== "number" || typeof data.total_pages !== "number") {
    throw new Error("Jobs API response is missing pagination fields");
  }
  const jobs = data.jobs.filter(isJob);
  const stats = isRecord(data.stats) ? data.stats : {};
  return {
    jobs,
    page: typeof data.page === "number" ? data.page : 1,
    per_page: typeof data.per_page === "number" ? data.per_page : jobs.length,
    total: data.total,
    total_pages: data.total_pages,
    stats: {
      open_count: typeof stats.open_count === "number" ? stats.open_count : data.total,
      closing_this_week: typeof stats.closing_this_week === "number" ? stats.closing_this_week : 0,
      last_synced_at: typeof stats.last_synced_at === "string" ? stats.last_synced_at : null,
    },
    facets: isRecord(data.facets) ? (data.facets as JobsFacets) : {},
    source_status: Array.isArray(data.source_status)
      ? (data.source_status.filter(
          (s) => isRecord(s) && typeof s.name === "string" && typeof s.status === "string",
        ) as SourceStatus[])
      : [],
  };
}

// ── Saved results (shown when the API fails) ──────────────────────────────────

/** How long a saved response may be shown in place of a live one. */
export const SAVED_RESULTS_TTL_MS = 10 * 60 * 1000;

const SAVED_PREFIX = "ndc.jobs.v1:";

type KeyValueStorage = Pick<Storage, "getItem" | "setItem">;

function defaultStorage(): KeyValueStorage | null {
  try {
    return typeof sessionStorage === "undefined" ? null : sessionStorage;
  } catch {
    return null; // storage can throw (blocked cookies, private mode)
  }
}

export function saveResults(
  queryString: string,
  data: JobsResponse,
  storage: KeyValueStorage | null = defaultStorage(),
  now: number = Date.now(),
): void {
  try {
    storage?.setItem(SAVED_PREFIX + queryString, JSON.stringify({ savedAt: now, data }));
  } catch {
    // Quota or access errors only cost us the fallback, never the page
  }
}

export function loadSavedResults(
  queryString: string,
  storage: KeyValueStorage | null = defaultStorage(),
  now: number = Date.now(),
): JobsResponse | null {
  try {
    const raw = storage?.getItem(SAVED_PREFIX + queryString);
    if (!raw) return null;
    const saved: unknown = JSON.parse(raw);
    if (!isRecord(saved) || typeof saved.savedAt !== "number") return null;
    if (now - saved.savedAt > SAVED_RESULTS_TTL_MS) return null;
    return parseJobsResponse(saved.data);
  } catch {
    return null;
  }
}
