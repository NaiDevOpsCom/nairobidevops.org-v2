import { DollarSign, Globe, MapPin, ShieldCheck } from "lucide-react";

import { companyInitials, formatAgo, formatSalary, isJobPath } from "@/components/jobs/format";
import type { Eligibility, Job } from "@/lib/jobsApi";

const ELIGIBILITY_BADGE: Record<Eligibility, { label: string; className: string }> = {
  africa_based: {
    label: "Africa-based",
    className: "bg-emerald-500/10 border-emerald-500/20 text-emerald-700 font-semibold",
  },
  open_worldwide: {
    label: "Open worldwide",
    className: "bg-emerald-500/10 border-emerald-500/20 text-emerald-700 font-semibold",
  },
  unclear: {
    label: "Eligibility unclear",
    className: "bg-muted/60 border-border text-muted-foreground",
  },
  restricted: {
    label: "Restricted",
    // red-700, not text-destructive: the token is 3.8:1 on white, below WCAG AA for text.
    className: "bg-destructive/10 border-destructive/30 text-red-700 font-semibold",
  },
};

/** Expiry urgency. The wording carries the meaning, so colour is never the only signal. */
function UrgencyIndicator({ job }: { readonly job: Job }) {
  if (job.closes_at === null || job.days_remaining === null) {
    return (
      <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <span className="h-1.5 w-1.5 rounded-full bg-muted-foreground/50" aria-hidden="true" />
        {formatAgo(job.posted_at)}
      </span>
    );
  }

  const days = job.days_remaining;

  if (days <= 0) {
    return (
      <span className="flex items-center gap-1.5 text-xs font-semibold text-red-700">
        <span
          className="h-1.5 w-1.5 rounded-full bg-destructive motion-safe:animate-pulse"
          aria-hidden="true"
        />
        Closing today
      </span>
    );
  }

  if (days <= 7) {
    return (
      <span className="flex items-center gap-1.5 text-xs font-semibold text-amber-700 ">
        <span className="h-1.5 w-1.5 rounded-full bg-amber-500" aria-hidden="true" />
        Closes in {days}d — act fast
      </span>
    );
  }

  if (days <= 14) {
    return (
      <span className="flex items-center gap-1.5 text-xs text-amber-700 ">
        <span className="h-1.5 w-1.5 rounded-full bg-amber-400" aria-hidden="true" />
        <span aria-hidden="true">⚠</span> Closes in {days}d
      </span>
    );
  }

  return (
    <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
      <span className="h-1.5 w-1.5 rounded-full bg-muted-foreground/50" aria-hidden="true" />
      Closes in {days}d
    </span>
  );
}

/** A single job listing card. */
export function JobCard({ job }: { readonly job: Job }) {
  const salary = formatSalary(job);
  const hasPage = isJobPath(job.page_path);
  const canApply = isJobPath(job.apply_path);
  const eligibility = ELIGIBILITY_BADGE[job.eligibility];

  return (
    <article
      className={[
        "relative flex flex-col md:flex-row gap-4 p-5 justify-between items-start md:items-center",
        "rounded-xl border transition-all duration-150",
        job.is_featured
          ? "bg-primary/5 border-primary/20 shadow-sm"
          : "bg-card border-border hover:bg-accent/30 hover:border-primary/20",
      ].join(" ")}
    >
      {job.is_featured && (
        <div className="absolute -top-2 left-4">
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-primary/20 text-blue-700 border border-primary/30">
            <span aria-hidden="true">⭐</span> Featured
          </span>
        </div>
      )}

      {/* Left: initials avatar + details (remote logos are blocked by the CSP) */}
      <div className="flex gap-4 items-start flex-1 w-full">
        <div
          aria-hidden="true"
          className="w-12 h-12 rounded-lg bg-accent/30 border border-border flex items-center justify-center shrink-0 text-sm font-bold text-muted-foreground"
        >
          {companyInitials(job.company)}
        </div>

        <div className="space-y-1.5 flex-1 min-w-0">
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <h3 className="text-base font-semibold text-foreground leading-snug">
              {hasPage ? (
                <a
                  href={job.page_path}
                  className="hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-sm"
                >
                  {job.title}
                </a>
              ) : (
                job.title
              )}
            </h3>
            <span className="text-sm text-muted-foreground">{job.company}</span>
          </div>

          <div className="flex flex-wrap items-center gap-2 pt-1">
            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs bg-blue-500/10 border border-blue-500/20 text-blue-700 font-medium">
              <MapPin className="h-3 w-3" aria-hidden="true" />
              {job.location_detail ??
                job.location_type?.replaceAll("_", " ") ??
                "Location not specified"}
            </span>

            <span
              title={job.eligibility_evidence ?? undefined}
              className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs border ${eligibility.className}`}
            >
              {(job.eligibility === "africa_based" || job.eligibility === "open_worldwide") && (
                <Globe className="h-3 w-3" aria-hidden="true" />
              )}
              {eligibility.label}
            </span>

            {job.verified && (
              <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs bg-primary/10 border border-primary/30 text-primary font-semibold">
                <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                Verified
              </span>
            )}

            <span className="inline-flex items-center px-2 py-0.5 rounded text-[10px] font-mono text-muted-foreground bg-muted/50">
              via {job.source}
            </span>

            {job.tags.slice(0, 3).map((tag) => (
              <span
                key={tag}
                className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-mono bg-muted/60 border border-border text-muted-foreground"
              >
                {tag}
              </span>
            ))}
            {job.tags.length > 3 && (
              <span className="text-xs text-muted-foreground">+{job.tags.length - 3}</span>
            )}
          </div>

          <div className="pt-0.5">
            {salary ? (
              <span className="inline-flex items-center gap-1 text-sm font-semibold text-foreground">
                <DollarSign className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
                {salary}
              </span>
            ) : (
              <span className="text-xs text-muted-foreground">Salary not disclosed</span>
            )}
          </div>
        </div>
      </div>

      {/* Right: urgency + apply (through the tracked redirect) */}
      <div className="flex flex-row md:flex-col items-center md:items-end justify-between md:justify-center gap-3 w-full md:w-auto shrink-0 pt-3 md:pt-0 border-t md:border-t-0 border-border">
        <UrgencyIndicator job={job} />

        <div className="flex flex-col items-end gap-1">
          {canApply ? (
            <a
              href={job.apply_path}
              target="_blank"
              rel="noopener noreferrer sponsored"
              className={[
                "inline-flex items-center justify-center font-semibold text-sm h-9 rounded-md px-5 transition-colors",
                job.is_featured
                  ? "bg-primary text-primary-foreground hover:bg-primary/90"
                  : "border border-primary text-primary hover:bg-primary hover:text-primary-foreground",
              ].join(" ")}
            >
              Apply
              <span aria-hidden="true">&nbsp;→</span>
              {/* Every card has an Apply link; name the role so a list of links makes sense. */}
              <span className="sr-only">
                {" "}
                for {job.title} at {job.company} (opens in a new tab)
              </span>
            </a>
          ) : (
            <button
              disabled
              className="inline-flex items-center justify-center font-semibold text-sm h-9 rounded-md px-5 bg-muted text-muted-foreground cursor-not-allowed opacity-60"
            >
              Apply
            </button>
          )}
          {job.is_affiliate && (
            <span className="text-xs text-muted-foreground">Affiliate link</span>
          )}
        </div>
      </div>
    </article>
  );
}
