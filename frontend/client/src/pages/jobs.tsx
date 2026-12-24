import { AlertCircle, ChevronDown, RefreshCw, Search, SlidersHorizontal, X } from "lucide-react";
import { useCallback, useState } from "react";

import Footer from "@/components/Footer";
import { SourceBanner, StaleBanner } from "@/components/jobs/Banners";
import { FilterPanel } from "@/components/jobs/FilterPanel";
import { formatAgo } from "@/components/jobs/format";
import { JobCard } from "@/components/jobs/JobCard";
import { JobCardSkeleton } from "@/components/jobs/JobCardSkeleton";
import { Pagination } from "@/components/jobs/Pagination";
import Navbar from "@/components/Navbar";
import Seo from "@/components/SEO";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { statisticsData } from "@/data/ndcData";
import { useJobs, type JobFilters } from "@/hooks/useJobs";
import {
  AFRICA_FRIENDLY,
  DEFAULT_FILTERS,
  LOCATION_OPTIONS,
  countActiveFilters,
  isAfricaFriendly,
  toggleIn,
  visibleSortOptions,
} from "@/lib/jobFilters";

function statNumber(id: string, fallback: string): string {
  return statisticsData.find((s) => s.id === id)?.number ?? fallback;
}

export default function Jobs() {
  const [filters, setFilters] = useState<JobFilters>(DEFAULT_FILTERS);
  const [isMobileFilterOpen, setIsMobileFilterOpen] = useState(false);

  const {
    jobs,
    total,
    page,
    totalPages,
    stats,
    facets,
    sourceStatus,
    isLoading,
    isFetching,
    isError,
    isStale,
    refetch,
  } = useJobs(filters);

  // Callers reset `page` to 1 in every patch except pagination itself.
  const patchFilters = useCallback((patch: Partial<JobFilters>) => {
    setFilters((prev) => ({ ...prev, ...patch }));
  }, []);

  // Relevance is only offered while a query exists, so an empty query must never
  // keep it selected. Only query changes touch `sort`; other patches leave it be.
  const patchQuery = useCallback((q: string) => {
    setFilters((prev) => {
      const next: JobFilters = { ...prev, q, page: 1 };
      if (q.trim() === "") next.sort = "newest";
      return next;
    });
  }, []);

  const clearFilters = useCallback(() => setFilters(DEFAULT_FILTERS), []);

  const activeFilterCount = countActiveFilters(filters);
  const africaFriendly = isAfricaFriendly(filters);

  const totalMembers = statNumber("community-members", "4000+");
  const totalEvents = statNumber("events", "70+");
  const totalPartners = statNumber("partners", "20+");

  const lastSync = formatAgo(stats.last_synced_at);

  return (
    <div className="min-h-screen bg-background text-foreground">
      <Seo
        title="DevOps Jobs for African Engineers"
        description="Curated DevOps, SRE, Cloud, and Platform Engineering roles for African engineers. Africa-friendly roles clearly marked. Updated daily."
      />
      <Navbar />

      {/* ── Hero ─────────────────────────────────────────────────────────── */}
      <section
        aria-labelledby="jobs-page-title"
        className="bg-accent/30 border-b border-border py-14"
      >
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 text-center space-y-6">
          <p className="text-xs font-mono tracking-widest text-muted-foreground uppercase">
            {"// open roles · updated daily"}
          </p>

          <h1
            id="jobs-page-title"
            className="text-4xl md:text-5xl font-bold tracking-tight text-foreground"
          >
            DevOps Jobs for African Engineers
          </h1>

          <p className="text-sm text-muted-foreground max-w-xl mx-auto">
            Curated DevOps, SRE, Cloud, and Platform Engineering roles. Africa-friendly roles
            clearly marked.
          </p>

          {/* Stats bar: every number comes from the API, nothing is counted client-side */}
          <div className="inline-flex flex-wrap items-center justify-center gap-x-4 gap-y-1 bg-ndc-darkblue text-white rounded-full px-6 py-2.5 text-xs font-mono shadow-md">
            <span className="font-semibold text-white">
              {isError ? "—" : `${stats.open_count} open roles`}
            </span>
            {stats.closing_this_week > 0 && (
              <>
                <span className="text-white/30 hidden md:inline">|</span>
                <span className="text-white/80">{stats.closing_this_week} closing this week</span>
              </>
            )}
            <span className="text-white/30 hidden md:inline">|</span>
            <span className="text-white/70">Updated {lastSync}</span>
          </div>

          {/* Search: results update as you type (debounced), so there is no submit button */}
          <div className="w-full max-w-2xl mx-auto flex gap-2.5 pt-2">
            <div className="relative flex-1">
              <Search className="absolute inset-y-0 left-3 my-auto h-4 w-4 text-muted-foreground pointer-events-none" />
              <input
                type="search"
                value={filters.q}
                maxLength={100}
                onChange={(e) => patchQuery(e.target.value)}
                placeholder="Search roles, companies, or technologies…"
                aria-label="Search jobs"
                className="w-full pl-10 pr-10 py-3 bg-card border border-border rounded-lg text-foreground placeholder-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring focus:ring-offset-2 focus:ring-offset-background text-sm transition-all"
              />
              {filters.q && (
                <button
                  onClick={() => patchQuery("")}
                  className="absolute inset-y-0 right-3 my-auto text-muted-foreground hover:text-foreground"
                  aria-label="Clear search"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>
          </div>

          {/* Quick filter pills */}
          <fieldset className="flex flex-wrap items-center justify-center gap-2 pt-1 m-0 min-w-0 border-0 px-0 pb-0">
            <legend className="sr-only">Quick filters</legend>
            {LOCATION_OPTIONS.map(({ label, value }) => {
              const active = filters.location_type.includes(value);
              return (
                <button
                  key={value}
                  onClick={() =>
                    patchFilters({
                      location_type: toggleIn(filters.location_type, value),
                      page: 1,
                    })
                  }
                  aria-pressed={active}
                  className={[
                    "px-3.5 py-1.5 rounded-full text-xs font-medium border transition-all",
                    active
                      ? "bg-primary text-primary-foreground border-primary"
                      : "border-border text-muted-foreground bg-card hover:bg-accent",
                  ].join(" ")}
                >
                  {label}
                </button>
              );
            })}
            <button
              aria-pressed={africaFriendly}
              onClick={() =>
                patchFilters({ eligibility: africaFriendly ? [] : AFRICA_FRIENDLY, page: 1 })
              }
              className={[
                "px-3.5 py-1.5 rounded-full text-xs font-medium border transition-all",
                africaFriendly
                  ? "bg-emerald-500 text-white border-emerald-500"
                  : "border-border text-muted-foreground bg-card hover:bg-accent",
              ].join(" ")}
            >
              <span aria-hidden="true">✓</span> Africa-friendly
            </button>
          </fieldset>
        </div>
      </section>

      {/* ── Main layout ──────────────────────────────────────────────────── */}
      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10">
        {/*
          Phone and tablet filter + sort bar. The sidebar needs a second column, which
          only fits from the lg breakpoint; below it the full panel used to sit above
          the results and push the first job more than a screen down at 768px.
        */}
        <div className="flex lg:hidden items-center justify-between mb-6 gap-3">
          <Sheet open={isMobileFilterOpen} onOpenChange={setIsMobileFilterOpen}>
            <SheetTrigger asChild>
              <Button variant="outline" className="flex items-center gap-2 bg-card border-border">
                <SlidersHorizontal className="h-4 w-4" />
                Filters
                {activeFilterCount > 0 && (
                  <>
                    <span
                      aria-hidden="true"
                      className="flex h-4 w-4 items-center justify-center rounded-full bg-primary text-[10px] font-bold text-primary-foreground"
                    >
                      {activeFilterCount}
                    </span>
                    <span className="sr-only">, {activeFilterCount} active</span>
                  </>
                )}
              </Button>
            </SheetTrigger>
            <SheetContent side="left" className="w-[280px] overflow-y-auto bg-card border-border">
              <SheetHeader className="sr-only">
                <SheetTitle>Filter roles</SheetTitle>
                <SheetDescription>
                  Filter by track, role type, location and who can apply
                </SheetDescription>
              </SheetHeader>
              <div className="py-6">
                <FilterPanel
                  idPrefix="sheet-"
                  filters={filters}
                  facets={facets}
                  onChange={patchFilters}
                  onClear={clearFilters}
                />
              </div>
            </SheetContent>
          </Sheet>

          <div className="relative flex items-center gap-2">
            <label htmlFor="sort-mobile" className="text-xs text-muted-foreground sr-only">
              Sort
            </label>
            <select
              id="sort-mobile"
              value={filters.sort}
              onChange={(e) =>
                patchFilters({ sort: e.target.value as JobFilters["sort"], page: 1 })
              }
              className="bg-card text-foreground border border-border rounded-md pl-3 pr-8 py-1.5 text-sm appearance-none focus:outline-none focus:ring-2 focus:ring-ring"
            >
              {visibleSortOptions(filters.q.trim().length > 0).map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <ChevronDown className="absolute right-2 h-4 w-4 text-muted-foreground pointer-events-none" />
          </div>
        </div>

        <div className="flex flex-col lg:flex-row gap-8">
          {/* Sidebar (desktop) */}
          <aside
            aria-label="Filters"
            className="hidden lg:block w-[240px] shrink-0 sticky top-24 self-start bg-card border border-border rounded-xl p-5 shadow-sm"
          >
            <FilterPanel
              idPrefix="sidebar-"
              filters={filters}
              facets={facets}
              onChange={patchFilters}
              onClear={clearFilters}
            />
          </aside>

          {/* Jobs list */}
          <section
            className="flex-1 space-y-4"
            aria-labelledby="job-listings-heading"
            aria-busy={isFetching}
          >
            <h2 id="job-listings-heading" className="sr-only">
              Job listings
            </h2>
            <SourceBanner sources={sourceStatus} />
            {isStale && <StaleBanner onRetry={refetch} />}

            <div className="flex items-center justify-between pb-4 border-b border-border">
              {/*
                A polite live region, not <output>: this is a status message, not a
                form calculation result, and a bare <output> is neither announced on
                update nor valid around the block content of the empty state below.
              */}
              <p
                role="status"
                aria-live="polite"
                aria-atomic="true"
                className="text-sm text-muted-foreground"
              >
                {isLoading ? (
                  "Loading…"
                ) : isError ? (
                  "Unavailable"
                ) : (
                  <>
                    <span className="font-bold text-foreground text-base">{total}</span>{" "}
                    {total === 1 ? "role" : "roles"} found
                    {isFetching && <span className="ml-2 text-xs">· updating…</span>}
                  </>
                )}
              </p>

              <div className="hidden lg:flex items-center gap-2">
                <label htmlFor="sort-desktop" className="text-xs text-muted-foreground">
                  Sort by
                </label>
                <div className="relative">
                  <select
                    id="sort-desktop"
                    value={filters.sort}
                    onChange={(e) =>
                      patchFilters({ sort: e.target.value as JobFilters["sort"], page: 1 })
                    }
                    className="bg-card text-foreground border border-border rounded-md pl-3 pr-8 py-1.5 text-sm appearance-none focus:outline-none focus:ring-2 focus:ring-ring"
                  >
                    {visibleSortOptions(filters.q.trim().length > 0).map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                  <ChevronDown className="absolute right-2 inset-y-0 my-auto h-4 w-4 text-muted-foreground pointer-events-none" />
                </div>
              </div>
            </div>

            {isLoading && (
              <div className="space-y-4">
                {Array.from({ length: 6 }, (_, i) => `skeleton-${i}`).map((id) => (
                  <JobCardSkeleton key={id} />
                ))}
              </div>
            )}

            {/* A failure is never shown as "no roles match" */}
            {!isLoading && isError && (
              <div
                role="alert"
                className="flex flex-col items-center gap-3 py-16 text-center bg-card border border-border rounded-xl"
              >
                <AlertCircle className="h-10 w-10 text-destructive/60" />
                <p className="font-medium text-foreground">Job listings temporarily unavailable</p>
                <p className="text-sm text-muted-foreground">
                  Check your connection or try again in a moment.
                </p>
                <Button variant="outline" className="mt-1 gap-2" onClick={refetch}>
                  <RefreshCw className="h-4 w-4" />
                  Retry
                </Button>
              </div>
            )}

            {!isLoading && !isError && jobs.length === 0 && (
              <div
                role="status"
                className="flex flex-col items-center gap-3 py-16 text-center bg-card border border-border rounded-xl"
              >
                <Search className="h-10 w-10 text-muted-foreground/40" aria-hidden="true" />
                <span className="font-medium text-foreground">No roles match your filters</span>
                <span className="block text-sm text-muted-foreground">
                  Try adjusting your filters or check back tomorrow — we update listings daily.
                </span>
                <Button variant="outline" className="mt-1" onClick={clearFilters}>
                  Clear all filters
                </Button>
              </div>
            )}

            {!isLoading && !isError && jobs.length > 0 && (
              <>
                {jobs.some((j) => j.is_featured) && (
                  <p className="text-xs font-mono text-primary">⭐ Featured Opportunities</p>
                )}

                <div className="space-y-3">
                  {jobs.map((job) => (
                    <JobCard key={job.id} job={job} />
                  ))}
                </div>

                <Pagination
                  page={page}
                  totalPages={totalPages}
                  onPage={(p) => {
                    patchFilters({ page: p });
                    window.scrollTo({ top: 0, behavior: "smooth" });
                  }}
                />
              </>
            )}
          </section>
        </div>
      </main>

      {/* ── Employer CTA ─────────────────────────────────────────────────── */}
      <section
        aria-labelledby="employer-cta-title"
        className="bg-ndc-darkblue text-[#F5F5F7] border-t border-white/10 py-16"
      >
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex flex-col lg:flex-row items-center justify-between gap-10">
            <div className="max-w-xl space-y-3 text-center lg:text-left">
              <p className="text-xs font-mono text-primary-light-blue uppercase tracking-widest">
                {"// for employers"}
              </p>
              <h2 id="employer-cta-title" className="text-2xl md:text-3xl font-bold">
                Hire DevOps talent across Africa
              </h2>
              <p className="text-sm text-white/70 leading-relaxed">
                Connect with our vetted community of SREs, Platform Engineers, and Cloud Architects.
                Post a role and reach engineers actively building Africa&apos;s infrastructure.
              </p>
              <div className="flex flex-wrap gap-3 justify-center lg:justify-start pt-2">
                <Button
                  asChild
                  className="flex items-center text-lg px-8 py-4 hover:bg-white hover:text-primary transition-colors duration-200 overflow-hidden"
                >
                  <a href="mailto:info@nairobidevops.org?subject=Job%20posting">Post a Job →</a>
                </Button>
                <Button
                  asChild
                  variant="outline"
                  className="flex items-center text-lg px-8 py-4 bg-white/10 border-white/20 text-white hover:bg-white hover:text-black overflow-hidden"
                >
                  <a href="mailto:info@nairobidevops.org?subject=Job%20featuring">
                    Learn about featuring
                  </a>
                </Button>
              </div>
            </div>

            <div className="grid grid-cols-3 gap-6 text-center shrink-0">
              {[
                { value: totalMembers, label: "Members" },
                { value: totalEvents, label: "Events" },
                { value: totalPartners, label: "Partners" },
              ].map(({ value, label }) => (
                <div key={label}>
                  <div className="text-3xl font-extrabold text-white">{value}</div>
                  <div className="text-xs font-bold uppercase tracking-widest text-primary-light-blue mt-1">
                    {label}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      <Footer />
    </div>
  );
}
