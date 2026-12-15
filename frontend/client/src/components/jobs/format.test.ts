import { describe, expect, it } from "vitest";

import { companyInitials, formatAgo, formatSalary, isJobPath } from "@/components/jobs/format";
import type { Job } from "@/lib/jobsApi";

const base = {
  salary_min: null,
  salary_max: null,
  salary_currency: "USD",
  salary_period: null,
} as unknown as Job;

describe("formatSalary", () => {
  it("returns null when undisclosed", () => expect(formatSalary(base)).toBeNull());

  it("handles range, from, up to and period", () => {
    expect(
      formatSalary({ ...base, salary_min: 1000, salary_max: 2000, salary_period: "monthly" }),
    ).toBe("$1,000 – $2,000 / mo");
    expect(formatSalary({ ...base, salary_min: 90000, salary_period: "annual" })).toBe(
      "From $90,000 / yr",
    );
    expect(formatSalary({ ...base, salary_max: 6000, salary_currency: "EUR" })).toBe(
      "Up to €6,000",
    );
  });
});

describe("formatAgo", () => {
  const now = Date.parse("2026-11-22T12:00:00Z");
  it("buckets hours, days and weeks", () => {
    expect(formatAgo("2026-11-22T11:30:00Z", now)).toBe("Just now");
    expect(formatAgo("2026-11-22T07:00:00Z", now)).toBe("5h ago");
    expect(formatAgo("2026-11-21T07:00:00Z", now)).toBe("Yesterday");
    expect(formatAgo("2026-11-18T12:00:00Z", now)).toBe("4d ago");
    expect(formatAgo("2026-11-01T12:00:00Z", now)).toBe("3 weeks ago");
  });
  it("is safe for null and garbage", () => {
    expect(formatAgo(null, now)).toBe("—");
    expect(formatAgo("not a date", now)).toBe("—");
  });
});

describe("companyInitials", () => {
  it("uses two initials, or two letters for one word", () => {
    expect(companyInitials("Jacaranda Health")).toBe("JH");
    expect(companyInitials("Safaricom")).toBe("SA");
    expect(companyInitials("  ")).toBe("?");
  });
});

describe("isJobPath", () => {
  it("accepts only /job/ server paths", () => {
    expect(isJobPath("/job/out/1")).toBe(true);
    expect(isJobPath("/job/senior-devops-engineer-1")).toBe(true);
  });
  it("rejects absolute, protocol-relative, traversal and script URLs", () => {
    for (const bad of [
      "https://evil.example",
      "//evil.example",
      "/job/../admin",
      "javascript:alert(1)",
      "/jobs",
      "",
    ]) {
      expect(isJobPath(bad), bad).toBe(false);
    }
  });
});
