import { Checkbox } from "@/components/ui/checkbox";
import {
  ELIGIBILITY_OPTIONS,
  EXPERIENCE_OPTIONS,
  LOCATION_OPTIONS,
  MAX_ROLE_FILTERS,
  POSTED_WITHIN_OPTIONS,
  TRACK_OPTIONS,
  countActiveFilters,
  roleOptionsFromFacets,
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
  /** Once this many are selected, every unchecked box is disabled. */
  readonly maxSelected?: number;
}

function CheckGroup<T extends string>({
  title,
  options,
  selected,
  counts,
  idPrefix,
  onToggle,
  first = false,
  maxSelected,
}: CheckGroupProps<T>) {
  const atLimit = maxSelected !== undefined && selected.length >= maxSelected;
  return (
    <div className={first ? "space-y-2.5" : "space-y-2.5 pt-4 border-t border-border"}>
      <span className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
        {title}
      </span>
      <div className="space-y-2">
        {options.map(({ label, value }) => {
          const id = `${idPrefix}${title}-${value}`.replace(/\s+/g, "-").toLowerCase();
          const isSelected = selected.includes(value);
          const disabled = atLimit && !isSelected;
          const hint = disabled
            ? `You can select at most ${maxSelected} ${title.toLowerCase()} options`
            : undefined;
          const hintId = disabled ? `${id}-hint` : undefined;
          return (
            <label
              key={value}
              htmlFor={id}
              title={hint}
              className={[
                "flex items-center gap-2.5 text-sm text-foreground",
                disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer",
              ].join(" ")}
            >
              <Checkbox
                id={id}
                checked={isSelected}
                disabled={disabled}
                aria-describedby={hintId}
                title={hint}
                onCheckedChange={() => onToggle(value)}
                className="border-border data-[state=checked]:bg-primary data-[state=checked]:border-primary"
              />
              <span className="flex-1">{label}</span>
              {counts?.[value] !== undefined && (
                <span className="text-xs text-muted-foreground">
                  {counts[value]}
                  {/* A bare number after the label means nothing when read aloud. */}
                  <span className="sr-only">{counts[value] === 1 ? " role" : " roles"}</span>
                </span>
              )}
              {hintId && (
                <span id={hintId} className="sr-only">
                  {hint}
                </span>
              )}
            </label>
          );
        })}
      </div>
    </div>
  );
}

interface SelectGroupProps<T extends string> {
  readonly title: string;
  readonly options: readonly { label: string; value: T }[];
  readonly value: T;
  readonly idPrefix: string;
  readonly onChange: (value: T) => void;
}

function SelectGroup<T extends string>({
  title,
  options,
  value,
  idPrefix,
  onChange,
}: SelectGroupProps<T>) {
  const id = `${idPrefix}${title}`.replace(/\s+/g, "-").toLowerCase();
  return (
    <div className="space-y-2.5 pt-4 border-t border-border">
      <label
        htmlFor={id}
        className="text-xs font-bold uppercase tracking-wider text-muted-foreground"
      >
        {title}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value as T)}
        className="w-full bg-card text-foreground border border-border rounded-md px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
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
  const roleOptions = roleOptionsFromFacets(facets, filters.role_type);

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

      {roleOptions.length > 0 && (
        <CheckGroup
          title="Role type"
          options={roleOptions.map((role) => ({ label: role, value: role }))}
          selected={filters.role_type}
          counts={facets.role_type}
          idPrefix={idPrefix}
          maxSelected={MAX_ROLE_FILTERS}
          onToggle={(v) => onChange({ role_type: toggleIn(filters.role_type, v), page: 1 })}
        />
      )}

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

      <SelectGroup
        title="Experience"
        options={EXPERIENCE_OPTIONS}
        value={filters.experience}
        idPrefix={idPrefix}
        onChange={(v) => onChange({ experience: v, page: 1 })}
      />

      <SelectGroup
        title="Posted within"
        options={POSTED_WITHIN_OPTIONS}
        value={filters.posted_within}
        idPrefix={idPrefix}
        onChange={(v) => onChange({ posted_within: v, page: 1 })}
      />
    </div>
  );
}
