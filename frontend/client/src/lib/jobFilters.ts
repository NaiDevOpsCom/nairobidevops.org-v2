// frontend/client/src/lib/jobFilters.ts
//
// Filter option lists and small pure helpers shared by the jobs page and its components.

import type {
  Eligibility,
  JobFilters,
  LocationType,
  RoleType,
  SortOption,
  Track,
} from "@/lib/jobsApi";

export const ROLE_OPTIONS: RoleType[] = [
  "DevOps Engineer",
  "SRE",
  "Platform Engineering",
  "Cloud Architect",
  "Backend Engineer",
  "Frontend Engineer",
  "Security",
  "Sysadmin",
];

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

/** Restricted is deliberately not offered: it stays hidden unless a link asks for it. */
export const ELIGIBILITY_OPTIONS: { label: string; value: Eligibility }[] = [
  { label: "Africa-based", value: "africa_based" },
  { label: "Open worldwide", value: "open_worldwide" },
  { label: "Unclear", value: "unclear" },
];

export const SORT_OPTIONS: { label: string; value: SortOption }[] = [
  { label: "Newest first", value: "newest" },
  { label: "Closing soon", value: "closing_soon" },
  { label: "Salary: high–low", value: "salary_desc" },
];

export const AFRICA_FRIENDLY: Eligibility[] = ["africa_based", "open_worldwide"];

export const DEFAULT_FILTERS: JobFilters = {
  q: "",
  track: [],
  role_type: [],
  location_type: [],
  eligibility: [],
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
    filters.eligibility.length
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
