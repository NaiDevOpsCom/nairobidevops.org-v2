/** Pagination controls. */
export function Pagination({
  page,
  totalPages,
  onPage,
}: {
  readonly page: number;
  readonly totalPages: number;
  readonly onPage: (p: number) => void;
}) {
  if (totalPages <= 1) return null;

  // Show at most 5 page numbers centred on the current page
  const range: number[] = [];
  const start = Math.max(1, Math.min(page - 2, totalPages - 4));
  const end = Math.min(totalPages, start + 4);
  for (let i = start; i <= end; i++) range.push(i);

  const edge =
    "px-3 py-1.5 text-sm whitespace-nowrap rounded-md border border-border text-muted-foreground hover:bg-accent transition-colors";

  return (
    // flex-wrap: with first, last and both ellipses the row is wider than a 360px
    // phone, and without wrapping "Next" ended up off-screen.
    <nav aria-label="Pagination" className="flex flex-wrap items-center justify-center gap-1 pt-6">
      <button
        onClick={() => onPage(page - 1)}
        disabled={page === 1}
        className={`${edge} disabled:opacity-40 disabled:cursor-not-allowed`}
      >
        <span aria-hidden="true">←</span> Prev
      </button>

      {start > 1 && (
        <>
          <button
            onClick={() => {
              onPage(1);
            }}
            aria-label="Page 1"
            className={edge}
          >
            1
          </button>
          {start > 2 && (
            <span aria-hidden="true" className="px-1 text-muted-foreground">
              …
            </span>
          )}
        </>
      )}

      {range.map((p) => (
        <button
          key={p}
          onClick={() => onPage(p)}
          aria-label={`Page ${p}`}
          aria-current={p === page ? "page" : undefined}
          className={[
            "px-3 py-1.5 text-sm rounded-md border transition-colors",
            p === page
              ? "bg-primary text-primary-foreground border-primary font-semibold"
              : "border-border text-muted-foreground hover:bg-accent",
          ].join(" ")}
        >
          {p}
        </button>
      ))}

      {end < totalPages && (
        <>
          {end < totalPages - 1 && (
            <span aria-hidden="true" className="px-1 text-muted-foreground">
              …
            </span>
          )}
          <button
            onClick={() => {
              onPage(totalPages);
            }}
            aria-label={`Page ${totalPages}`}
            className={edge}
          >
            {totalPages}
          </button>
        </>
      )}

      <button
        onClick={() => onPage(page + 1)}
        disabled={page === totalPages}
        className={`${edge} disabled:opacity-40 disabled:cursor-not-allowed`}
      >
        Next <span aria-hidden="true">→</span>
      </button>
    </nav>
  );
}
