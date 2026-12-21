// frontend/client/src/lib/jobsApi.ts
//
// Types, request building, response validation and the saved-results cache for the
// Django job API. Contract: docs/jobs-api-contract.md. No React in this file.

import { MAX_ROLE_FILTERS } from "@/lib/jobFilters";

// ── Types ─────────────────────────────────────────────────────────────────────

export type LocationType = "africa_remote" | "africa_onsite" | "international_remote";

export type SortOption = "newest" | "closing_soon" | "salary_desc" | "relevance";

export type Track = "core" | "security" | "software" | "data_ai" | "product" | "qa";

export type Eligibility = "africa_based" | "open_worldwide" | "unclear" | "restricted";

export type Experience = "junior" | "senior" | "lead" | "unspecified";

export type PostedWithin = "24h" | "7d" | "30d";

/** Role names are classifier-defined strings from `facets.role_type`, not a fixed frontend enum. */
export type RoleType = string;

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
  role_type: RoleType;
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
  experience_level?: string;
}

export interface JobFilters {
  /** Full-text search across title, company and tags (max 100 characters) */
  q: string;
  track: Track[];
  role_type: RoleType[];
  location_type: LocationType[];
  /** Empty means the API default: Africa-based, Open worldwide and Unclear (Restricted hidden) */
  eligibility: Eligibility[];
  experience: Experience | "";
  posted_within: PostedWithin | "";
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

/**
 * Same-origin default: the Vite dev proxy in development, Apache in production.
 * `VITE_API_URL` must be the **API root** (e.g. `https://nairobidevops.org/job/api`),
 * never the site root — requests are `${base}/jobs`.
 */
const DEFAULT_API_BASE = "/job/api";

/**
 * Normalise a configured API base. An unset or blank value falls back to the
 * same-origin default, and trailing slashes are stripped so `${base}/jobs` can
 * never produce a double slash.
 */
export function resolveApiBase(raw: string | undefined = import.meta.env.VITE_API_URL): string {
  const trimmed = (raw ?? "").trim().replace(/\/+$/, "");
  return trimmed === "" ? DEFAULT_API_BASE : trimmed;
}

export const API_BASE = resolveApiBase();

function normalizeEnum<T extends string>(value: unknown, allowed: readonly T[]): T | "" {
  return typeof value === "string" && (allowed as readonly string[]).includes(value)
    ? (value as T)
    : "";
}

function normalizeSort(value: unknown): SortOption {
  return typeof value === "string" && (SORT_OPTIONS as readonly string[]).includes(value)
    ? (value as SortOption)
    : "newest";
}

/** Validate filter values; invalid/missing become empty/defaults. */
export function normalizeFilters(filters: JobFilters): JobFilters {
  return {
    ...filters,
    q: typeof filters.q === "string" ? filters.q : "",
    experience: normalizeEnum(filters.experience, EXPERIENCES) as Experience | "",
    posted_within: normalizeEnum(filters.posted_within, POSTED_WITHIN_VALUES) as PostedWithin | "",
    sort: normalizeSort(filters.sort),
  };
}

/** Only params with a value are sent, and the array order is stable so it can key a cache. */
export function buildQueryString(filters: JobFilters): string {
  const normalized = normalizeFilters(filters);
  const params = new URLSearchParams();
  const q = normalized.q.trim();
  if (q) params.set("q", q);
  if (normalized.track.length > 0) params.set("track", normalized.track.join(","));
  // The API caps this CSV at 10 values; keep the request within the documented contract.
  if (normalized.role_type.length > 0) {
    params.set("role_type", normalized.role_type.slice(0, MAX_ROLE_FILTERS).join(","));
  }
  if (normalized.location_type.length > 0) {
    params.set("location_type", normalized.location_type.join(","));
  }
  if (normalized.eligibility.length > 0)
    params.set("eligibility", normalized.eligibility.join(","));
  if (normalized.experience) params.set("experience", normalized.experience);
  if (normalized.posted_within) params.set("posted_within", normalized.posted_within);
  if (normalized.sort !== "newest") params.set("sort", normalized.sort);
  params.set("page", String(normalized.page));
  params.set("per_page", String(normalized.per_page));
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
  const url = `${API_BASE}/jobs?${queryString}`;
  const response = await fetch(url, {
    signal,
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    // The URL is in the message on purpose: a wrong API base shows up as a 404
    // here, and the console log is how that gets diagnosed.
    throw new ApiError(response.status, `Jobs API returned ${response.status} for ${url}`);
  }
  return parseJobsResponse(await response.json());
}

// ── Response validation ───────────────────────────────────────────────────────

const ELIGIBILITIES: readonly string[] = [
  "africa_based",
  "open_worldwide",
  "unclear",
  "restricted",
];
const TRACKS: readonly string[] = ["core", "security", "software", "data_ai", "product", "qa"];
const LOCATION_TYPES: readonly string[] = [
  "africa_remote",
  "africa_onsite",
  "international_remote",
];
const EXPERIENCES: readonly string[] = ["junior", "senior", "lead", "unspecified"];
const POSTED_WITHIN_VALUES: readonly string[] = ["24h", "7d", "30d"];
const SORT_OPTIONS: readonly string[] = ["newest", "closing_soon", "salary_desc", "relevance"];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asString(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function asBoolean(value: unknown): boolean {
  return value === true;
}

function asNumberOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/**
 * Coerce one job. Identity fields are required; enum fields are validated and
 * fall back to the safest label instead of dropping the listing or crashing the
 * card (an unknown eligibility must never render as "Africa-based").
 */
function normalizeJob(value: unknown): Job | null {
  if (!isRecord(value)) return null;
  const { id, title, company, page_path, apply_path, tags } = value;
  if (
    typeof id !== "number" ||
    typeof title !== "string" ||
    typeof company !== "string" ||
    typeof page_path !== "string" ||
    typeof apply_path !== "string" ||
    !Array.isArray(tags)
  ) {
    return null;
  }

  const eligibility = asString(value.eligibility);
  const track = asString(value.track);
  const locationType = asString(value.location_type);

  return {
    id,
    slug: asString(value.slug),
    page_path,
    apply_path,
    is_affiliate: asBoolean(value.is_affiliate),
    title,
    company,
    role_type: asString(value.role_type),
    track: (TRACKS.includes(track) ? track : "core") as Track,
    location_type: (LOCATION_TYPES.includes(locationType)
      ? locationType
      : null) as LocationType | null,
    location_detail: typeof value.location_detail === "string" ? value.location_detail : null,
    eligibility: (ELIGIBILITIES.includes(eligibility) ? eligibility : "unclear") as Eligibility,
    eligibility_evidence:
      typeof value.eligibility_evidence === "string" ? value.eligibility_evidence : null,
    verified: asBoolean(value.verified),
    salary_min: asNumberOrNull(value.salary_min),
    salary_max: asNumberOrNull(value.salary_max),
    salary_currency: typeof value.salary_currency === "string" ? value.salary_currency : null,
    salary_period:
      value.salary_period === "monthly" || value.salary_period === "annual"
        ? value.salary_period
        : null,
    tags: tags.filter((tag): tag is string => typeof tag === "string"),
    source: asString(value.source),
    posted_at: asString(value.posted_at),
    closes_at: typeof value.closes_at === "string" ? value.closes_at : null,
    days_remaining: asNumberOrNull(value.days_remaining),
    is_featured: asBoolean(value.is_featured),
    experience_level: asString(value.experience_level) || undefined,
  };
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
  const jobs = data.jobs.map(normalizeJob).filter((job): job is Job => job !== null);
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
          (s) => isRecord(s) && typeof s.name === "string" && typeof s.status === "string"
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
  now: number = Date.now()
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
  now: number = Date.now()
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
