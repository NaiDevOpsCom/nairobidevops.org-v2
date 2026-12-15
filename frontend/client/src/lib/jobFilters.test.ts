import { describe, expect, it } from "vitest";

import {
  AFRICA_FRIENDLY,
  DEFAULT_FILTERS,
  ELIGIBILITY_OPTIONS,
  LOCATION_OPTIONS,
  ROLE_OPTIONS,
  SORT_OPTIONS,
  TRACK_OPTIONS,
  countActiveFilters,
  isAfricaFriendly,
  toggleIn,
} from "@/lib/jobFilters";

describe("countActiveFilters", () => {
  it("is zero for the default filters (q, sort, page and per_page do not count)", () => {
    expect(countActiveFilters(DEFAULT_FILTERS)).toBe(0);
    expect(
      countActiveFilters({ ...DEFAULT_FILTERS, q: "sre", sort: "closing_soon", page: 4 })
    ).toBe(0);
  });

  it("adds up every selection across all four groups", () => {
    expect(
      countActiveFilters({
        ...DEFAULT_FILTERS,
        track: ["core", "security"],
        role_type: ["SRE"],
        location_type: ["africa_remote"],
        eligibility: ["africa_based", "open_worldwide"],
      })
    ).toBe(6);
  });
});

describe("option lists", () => {
  it("never offers Restricted: it is only reachable through an explicit link", () => {
    expect(ELIGIBILITY_OPTIONS.map((o) => o.value)).not.toContain("restricted");
  });

  it("keeps value lists free of duplicates so a checkbox maps to one filter", () => {
    for (const options of [TRACK_OPTIONS, LOCATION_OPTIONS, ELIGIBILITY_OPTIONS, SORT_OPTIONS]) {
      const values = options.map((o) => o.value);
      expect(new Set(values).size).toBe(values.length);
    }
    expect(new Set(ROLE_OPTIONS).size).toBe(ROLE_OPTIONS.length);
  });

  it("has a role option for every role type the contract documents", () => {
    expect(ROLE_OPTIONS).toEqual(
      expect.arrayContaining(["DevOps Engineer", "SRE", "Security", "Sysadmin"])
    );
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
