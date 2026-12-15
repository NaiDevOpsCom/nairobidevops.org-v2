import { AlertTriangle, RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { SourceStatus } from "@/lib/jobsApi";

/** Names degraded sources without blocking the other listings. */
export function SourceBanner({ sources }: { readonly sources: readonly SourceStatus[] }) {
  const unhealthy = sources.filter((s) => s.status !== "ok");
  if (unhealthy.length === 0) return null;
  const names = unhealthy.map((s) => s.name).join(", ");
  return (
    <div
      role="status"
      className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
    >
      <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" aria-hidden="true" />
      <span>
        {names} {unhealthy.length === 1 ? "is" : "are"} temporarily unavailable, so some listings
        may be out of date.
      </span>
    </div>
  );
}

/** Shown when the API failed and the page is displaying a recent saved response. */
export function StaleBanner({ onRetry }: { readonly onRetry: () => void }) {
  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
    >
      <span className="flex items-start gap-2">
        <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" aria-hidden="true" />
        Showing saved results. Live listings are temporarily unavailable.
      </span>
      <Button variant="outline" size="sm" className="gap-2" onClick={onRetry}>
        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
        Retry
      </Button>
    </div>
  );
}
