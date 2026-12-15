/** Loading skeleton that matches the JobCard dimensions. */
export function JobCardSkeleton() {
  return (
    <div className="flex gap-4 p-5 rounded-xl border border-border bg-card motion-safe:animate-pulse">
      <div className="w-12 h-12 rounded-lg bg-muted shrink-0" />
      <div className="flex-1 space-y-3">
        <div className="h-4 w-2/5 bg-muted rounded" />
        <div className="h-3 w-3/5 bg-muted rounded" />
        <div className="flex gap-2">
          <div className="h-5 w-24 bg-muted rounded-full" />
          <div className="h-5 w-20 bg-muted rounded-full" />
          <div className="h-5 w-16 bg-muted rounded-full" />
        </div>
      </div>
    </div>
  );
}
