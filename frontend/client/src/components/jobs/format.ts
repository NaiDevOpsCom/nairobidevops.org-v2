// frontend/client/src/components/jobs/format.ts
//
// Pure display helpers for job cards and the hero stats bar.

import type { Job } from "@/lib/jobsApi";

/** Map of common currency codes to their symbols. */
const CURRENCY_SYMBOLS: Record<string, string> = {
  USD: "$",
  EUR: "€",
  GBP: "£",
  JPY: "¥",
  AUD: "A$",
  CAD: "C$",
  CHF: "CHF ",
  INR: "₹",
  NGN: "₦",
  KES: "KSh ",
  ZAR: "R ",
  GHS: "GH₵ ",
};

/** Resolve a currency code to a display symbol; falls back to the code itself. */
export function currencySymbol(code: string): string {
  return CURRENCY_SYMBOLS[code] ?? `${code} `;
}

/**
 * Format a salary range for display.
 * Returns null when both min and max are null (not disclosed).
 */
export function formatSalary(job: Job): string | null {
  const { salary_min: min, salary_max: max } = job;
  if (min === null && max === null) return null;
  const symbol = currencySymbol(job.salary_currency ?? "USD");
  const period =
    job.salary_period === "annual" ? " / yr" : job.salary_period === "monthly" ? " / mo" : "";

  if (min !== null && max !== null) {
    return `${symbol}${min.toLocaleString()} – ${symbol}${max.toLocaleString()}${period}`;
  }
  if (min !== null) return `From ${symbol}${min.toLocaleString()}${period}`;
  return `Up to ${symbol}${(max as number).toLocaleString()}${period}`;
}

/** "Just now", "5h ago", "Yesterday", "3d ago", "2 weeks ago". Returns "—" for null or bad input. */
export function formatAgo(iso: string | null, now: number = Date.now()): string {
  if (!iso) return "—";
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "—";
  const hours = Math.floor((now - then) / (1000 * 60 * 60));
  if (hours < 1) return "Just now";
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days === 1) return "Yesterday";
  if (days < 7) return `${days}d ago`;
  const weeks = Math.floor(days / 7);
  return weeks === 1 ? "1 week ago" : `${weeks} weeks ago`;
}

/** Up to two initials from a company name, for the avatar. */
export function companyInitials(name: string): string {
  const words = name
    .replace(/[^\p{L}\p{N}\s]/gu, " ")
    .split(/\s+/)
    .filter(Boolean);
  if (words.length === 0) return "?";
  const letters =
    words.length === 1 ? Array.from(words[0]).slice(0, 2) : words.slice(0, 2).map((w) => w[0]);
  return letters.join("").toUpperCase();
}

/** Only server-relative paths under /job/ may be linked. Rejects //host and absolute URLs. */
export function isJobPath(path: string): boolean {
  return /^\/job\/[A-Za-z0-9\-_./]+$/.test(path) && !path.includes("..");
}
