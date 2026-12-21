import { describe, expect, it } from "vitest";

import {
  AFRICA_FRIENDLY,
  DEFAULT_FILTERS,
  ELIGIBILITY_OPTIONS,
  EXPERIENCE_OPTIONS,
  LOCATION_OPTIONS,
  MAX_ROLE_FILTERS,
  POSTED_WITHIN_OPTIONS,
  SORT_OPTIONS,
  TRACK_OPTIONS,
  countActiveFilters,
  isAfricaFriendly,
  roleOptionsFromFacets,
  toggleIn,
  visibleSortOptions,
} from "@/lib/jobFilters";

describe("countActiveFilters", () => {
  it("is zero for the default filters (q, sort, page and per_page do not count)", () => {
    expect(countActiveFilters(DEFAULT_FILTERS)).toBe(0);
    expect(
      countActiveFilters({ ...DEFAULT_FILTERS, q: "sre", sort: "closing_soon", page: 4 })
    ).toBe(0);
  });

  it("adds up every selection across all groups", () => {
    expect(
      countActiveFilters({
        ...DEFAULT_FILTERS,
        track: ["core", "security"],
        role_type: ["SRE"],
        location_type: ["africa_remote"],
        eligibility: ["africa_based", "open_worldwide"],
        experience: "senior",
        posted_within: "7d",
      })
    ).toBe(8);
  });

  it("counts each of the new single-select filters once", () => {
    expect(countActiveFilters({ ...DEFAULT_FILTERS, experience: "junior" })).toBe(1);
    expect(countActiveFilters({ ...DEFAULT_FILTERS, posted_within: "24h" })).toBe(1);
  });
});

describe("option lists", () => {
  it("offers Restricted with a clear label, off by default", () => {
    expect(ELIGIBILITY_OPTIONS).toContainEqual({
      label: "Restricted (not open to Africa)",
      value: "restricted",
    });
    expect(DEFAULT_FILTERS.eligibility).toEqual([]);
  });

  it("offers Unspecified as an experience option", () => {
    expect(EXPERIENCE_OPTIONS).toContainEqual({ label: "Unspecified", value: "unspecified" });
  });

  it("keeps value lists free of duplicates so a checkbox maps to one filter", () => {
    for (const options of [
      TRACK_OPTIONS,
      LOCATION_OPTIONS,
      ELIGIBILITY_OPTIONS,
      EXPERIENCE_OPTIONS,
      POSTED_WITHIN_OPTIONS,
      SORT_OPTIONS,
    ]) {
      const values = options.map((o) => o.value);
      expect(new Set(values).size).toBe(values.length);
    }
  });
});

describe("role filter cap", () => {
  it("matches the API's documented 10-value limit", () => {
    expect(MAX_ROLE_FILTERS).toBe(10);
  });
});

describe("roleOptionsFromFacets", () => {
  it("returns sorted, deduped role names, excluding Uncategorised", () => {
    expect(
      roleOptionsFromFacets(
        { role_type: { SRE: 3, "Cloud Engineer": 2, Uncategorised: 1, "AI/ML Engineer": 4 } },
        []
      )
    ).toEqual(["AI/ML Engineer", "Cloud Engineer", "SRE"]);
  });

  it("keeps selected values even when facets lack them", () => {
    expect(roleOptionsFromFacets({ role_type: { SRE: 1 } }, ["Legacy Role", "SRE"])).toEqual([
      "Legacy Role",
      "SRE",
    ]);
  });

  it("returns only selected values when facets are empty", () => {
    expect(roleOptionsFromFacets({}, ["SRE"])).toEqual(["SRE"]);
    expect(roleOptionsFromFacets({}, [])).toEqual([]);
  });
});

describe("visibleSortOptions", () => {
  it("offers the three base sorts without a query", () => {
    expect(visibleSortOptions(false).map((o) => o.value)).toEqual([
      "newest",
      "closing_soon",
      "salary_desc",
    ]);
  });

  it("adds Relevance only when a query is present", () => {
    expect(visibleSortOptions(true).map((o) => o.value)).toEqual([
      "newest",
      "closing_soon",
      "salary_desc",
      "relevance",
    ]);
  });
});

describe("AFRICA_FRIENDLY", () => {
  it("is exactly Africa-based plus Open worldwide", () => {
    expect(AFRICA_FRIENDLY).toEqual(["africa_based", "open_worldwide"]);
  });
});

describe("isAfricaFriendly", () => {
  it("rejects a superset, a subset and an unrelated selection", () => {
    expect(
      isAfricaFriendly({
        ...DEFAULT_FILTERS,
        eligibility: ["africa_based", "open_worldwide", "unclear"],
      })
    ).toBe(false);
    expect(isAfricaFriendly({ ...DEFAULT_FILTERS, eligibility: ["africa_based"] })).toBe(false);
    expect(isAfricaFriendly({ ...DEFAULT_FILTERS, eligibility: ["restricted"] })).toBe(false);
  });
});

describe("toggleIn", () => {
  it("adds in order and removes without mutating the source", () => {
    const source = ["a", "b"] as const;
    expect(toggleIn(source, "c")).toEqual(["a", "b", "c"]);
    expect(toggleIn(source, "a")).toEqual(["b"]);
    expect(source).toEqual(["a", "b"]);
  });

  it("returns a new array even when removing the only item", () => {
    const source = ["a"] as const;
    const next = toggleIn(source, "a");
    expect(next).toEqual([]);
    expect(next).not.toBe(source);
  });
});
