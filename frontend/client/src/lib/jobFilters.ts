// frontend/client/src/lib/jobFilters.ts
//
// Filter option lists and small pure helpers shared by the jobs page and its components.

import type {
  Eligibility,
  Experience,
  JobFilters,
  JobsFacets,
  LocationType,
  PostedWithin,
  SortOption,
  Track,
} from "@/lib/jobsApi";

/** The API rejects a role_type CSV longer than this (documented 10-value cap). */
export const MAX_ROLE_FILTERS = 10;

export const TRACK_OPTIONS: { label: string; value: Track }[] = [
  { label: "Core (DevOps, SRE, Cloud)", value: "core" },
  { label: "Security", value: "security" },
  { label: "Software", value: "software" },
  { label: "Data & AI", value: "data_ai" },
  { label: "Product", value: "product" },
  { label: "QA", value: "qa" },
];

export const LOCATION_OPTIONS: { label: string; value: LocationType }[] = [
  { label: "Africa Remote", value: "africa_remote" },
  { label: "Africa Onsite", value: "africa_onsite" },
  { label: "International Remote", value: "international_remote" },
];

/** Restricted is opt-in: it is visible but off by default in DEFAULT_FILTERS. */
export const ELIGIBILITY_OPTIONS: { label: string; value: Eligibility }[] = [
  { label: "Africa-based", value: "africa_based" },
  { label: "Open worldwide", value: "open_worldwide" },
  { label: "Unclear", value: "unclear" },
  { label: "Restricted (not open to Africa)", value: "restricted" },
];

export const EXPERIENCE_OPTIONS: { label: string; value: Experience | "" }[] = [
  { label: "Any", value: "" },
  { label: "Junior", value: "junior" },
  { label: "Senior", value: "senior" },
  { label: "Lead", value: "lead" },
  { label: "Unspecified", value: "unspecified" },
];

export const POSTED_WITHIN_OPTIONS: { label: string; value: PostedWithin | "" }[] = [
  { label: "Any", value: "" },
  { label: "Last 24 hours", value: "24h" },
  { label: "Last 7 days", value: "7d" },
  { label: "Last 30 days", value: "30d" },
];

export const SORT_OPTIONS: { label: string; value: SortOption }[] = [
  { label: "Newest first", value: "newest" },
  { label: "Closing soon", value: "closing_soon" },
  { label: "Salary: high–low", value: "salary_desc" },
];

/** Relevance requires a query, so it is only offered when one is present. */
export function visibleSortOptions(hasQuery: boolean): { label: string; value: SortOption }[] {
  return hasQuery ? [...SORT_OPTIONS, { label: "Relevance", value: "relevance" }] : SORT_OPTIONS;
}

/** Role names from API facets, sorted, deduped, with selected values retained. */
export function roleOptionsFromFacets(facets: JobsFacets, selected: readonly string[]): string[] {
  const names = new Set<string>(selected);
  for (const name of Object.keys(facets.role_type ?? {})) {
    if (name !== "Uncategorised") names.add(name);
  }
  return [...names].sort((a, b) => a.localeCompare(b));
}

export const AFRICA_FRIENDLY: Eligibility[] = ["africa_based", "open_worldwide"];

export const DEFAULT_FILTERS: JobFilters = {
  q: "",
  track: [],
  role_type: [],
  location_type: [],
  eligibility: [],
  experience: "",
  posted_within: "",
  sort: "newest",
  page: 1,
  per_page: 20,
};

/** Number of active filters (excludes page, per_page, sort and q). */
export function countActiveFilters(filters: JobFilters): number {
  return (
    filters.track.length +
    filters.role_type.length +
    filters.location_type.length +
    filters.eligibility.length +
    (filters.experience ? 1 : 0) +
    (filters.posted_within ? 1 : 0)
  );
}

/** Add the value if absent, remove it if present. Never mutates. */
export function toggleIn<T>(list: readonly T[], value: T): T[] {
  return list.includes(value) ? list.filter((item) => item !== value) : [...list, value];
}

/** The hero pill: exactly Africa-based plus Open worldwide. */
export function isAfricaFriendly(filters: JobFilters): boolean {
  return (
    filters.eligibility.length === AFRICA_FRIENDLY.length &&
    AFRICA_FRIENDLY.every((value) => filters.eligibility.includes(value))
  );
}
