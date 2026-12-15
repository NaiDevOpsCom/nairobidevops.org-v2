import { Checkbox } from "@/components/ui/checkbox";
import {
  ELIGIBILITY_OPTIONS,
  LOCATION_OPTIONS,
  ROLE_OPTIONS,
  TRACK_OPTIONS,
  countActiveFilters,
  toggleIn,
} from "@/lib/jobFilters";
import type { JobFilters, JobsFacets } from "@/lib/jobsApi";

interface CheckGroupProps<T extends string> {
  readonly title: string;
  readonly options: readonly { label: string; value: T }[];
  readonly selected: readonly T[];
  readonly counts?: Record<string, number>;
  readonly idPrefix: string;
  readonly onToggle: (value: T) => void;
  readonly first?: boolean;
}

function CheckGroup<T extends string>({
  title,
  options,
  selected,
  counts,
  idPrefix,
  onToggle,
  first = false,
}: CheckGroupProps<T>) {
  return (
    <div className={first ? "space-y-2.5" : "space-y-2.5 pt-4 border-t border-border"}>
      <span className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
        {title}
      </span>
      <div className="space-y-2">
        {options.map(({ label, value }) => {
          const id = `${idPrefix}${title}-${value}`.replace(/\s+/g, "-").toLowerCase();
          return (
            <label
              key={value}
              htmlFor={id}
              className="flex items-center gap-2.5 text-sm text-foreground cursor-pointer"
            >
              <Checkbox
                id={id}
                checked={selected.includes(value)}
                onCheckedChange={() => onToggle(value)}
                className="border-border data-[state=checked]:bg-primary data-[state=checked]:border-primary"
              />
              <span className="flex-1">{label}</span>
              {counts?.[value] !== undefined && (
                <span className="text-xs text-muted-foreground">{counts[value]}</span>
              )}
            </label>
          );
        })}
      </div>
    </div>
  );
}

/**
 * Filter panel, rendered in both the desktop sidebar and the mobile sheet.
 * `idPrefix` keeps checkbox ids unique when both are in the DOM.
 */
export function FilterPanel({
  filters,
  facets,
  onChange,
  onClear,
  idPrefix,
}: {
  readonly filters: JobFilters;
  readonly facets: JobsFacets;
  readonly onChange: (patch: Partial<JobFilters>) => void;
  readonly onClear: () => void;
  readonly idPrefix: string;
}) {
  const activeCount = countActiveFilters(filters);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between border-b border-border pb-4">
        <div>
          <h2 className="text-sm font-bold text-foreground">Filter roles</h2>
          {activeCount > 0 && <p className="text-xs text-muted-foreground">{activeCount} active</p>}
        </div>
        {activeCount > 0 && (
          <button
            onClick={onClear}
            className="text-xs font-semibold text-primary hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            Clear all
          </button>
        )}
      </div>

      <CheckGroup
        first
        title="Track"
        options={TRACK_OPTIONS}
        selected={filters.track}
        counts={facets.track}
        idPrefix={idPrefix}
        onToggle={(v) => onChange({ track: toggleIn(filters.track, v), page: 1 })}
      />

      <CheckGroup
        title="Role type"
        options={ROLE_OPTIONS.map((role) => ({ label: role, value: role }))}
        selected={filters.role_type}
        counts={facets.role_type}
        idPrefix={idPrefix}
        onToggle={(v) => onChange({ role_type: toggleIn(filters.role_type, v), page: 1 })}
      />

      <CheckGroup
        title="Location"
        options={LOCATION_OPTIONS}
        selected={filters.location_type}
        counts={facets.location_type}
        idPrefix={idPrefix}
        onToggle={(v) => onChange({ location_type: toggleIn(filters.location_type, v), page: 1 })}
      />

      <CheckGroup
        title="Who can apply"
        options={ELIGIBILITY_OPTIONS}
        selected={filters.eligibility}
        counts={facets.eligibility}
        idPrefix={idPrefix}
        onToggle={(v) => onChange({ eligibility: toggleIn(filters.eligibility, v), page: 1 })}
      />
    </div>
  );
}
