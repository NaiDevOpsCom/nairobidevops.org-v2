import { afterEach, describe, expect, it, vi } from "vitest";

import { FilterPanel } from "@/components/jobs/FilterPanel";
import { DEFAULT_FILTERS } from "@/lib/jobFilters";
import type { JobFilters, JobsFacets } from "@/lib/jobsApi";
import { cleanupMounted, click, mount, text } from "@/test/reactHarness";

afterEach(async () => {
  await cleanupMounted();
});

function checkboxFor(container: ParentNode, label: string): HTMLElement {
  const labelElement = [...container.querySelectorAll("label")].find((element) =>
    (element.textContent ?? "").trim().startsWith(label)
  );
  const input = labelElement?.querySelector('[role="checkbox"]');
  if (!input) throw new Error(`No checkbox labelled ${label}`);
  return input as HTMLElement;
}

function renderPanel({
  filters = DEFAULT_FILTERS,
  facets = {},
  onChange = () => undefined,
  onClear = () => undefined,
  idPrefix = "sidebar-",
}: {
  filters?: JobFilters;
  facets?: JobsFacets;
  onChange?: (patch: Partial<JobFilters>) => void;
  onClear?: () => void;
  idPrefix?: string;
}) {
  return mount(
    <FilterPanel
      filters={filters}
      facets={facets}
      onChange={onChange}
      onClear={onClear}
      idPrefix={idPrefix}
    />
  );
}

describe("FilterPanel structure", () => {
  it("renders all four filter groups", async () => {
    const { container } = await renderPanel({});
    const rendered = text(container);

    for (const group of ["Track", "Role type", "Location", "Who can apply"]) {
      expect(rendered).toContain(group);
    }
  });

  it("shows facet counts next to the matching option only", async () => {
    const { container } = await renderPanel({
      facets: { track: { core: 7 }, location_type: { africa_remote: 3 } },
    });

    const coreRow = [...container.querySelectorAll("label")].find((l) =>
      (l.textContent ?? "").includes("Core (DevOps, SRE, Cloud)")
    );
    expect(coreRow?.textContent).toContain("7");

    // A group with no counts must not render a stray 0.
    const securityRow = [...container.querySelectorAll("label")].find((l) =>
      (l.textContent ?? "").includes("Security")
    );
    expect(securityRow?.textContent?.trim()).toBe("Security");
  });

  it("never offers the Restricted eligibility filter", async () => {
    const { container } = await renderPanel({});
    expect(text(container)).not.toContain("Restricted");
  });

  it("namespaces checkbox ids so the sidebar and sheet can coexist", async () => {
    const sidebar = await renderPanel({ idPrefix: "sidebar-" });
    const sheet = await renderPanel({ idPrefix: "sheet-" });

    const sidebarIds = [...sidebar.container.querySelectorAll('[role="checkbox"]')].map(
      (el) => el.id
    );
    const sheetIds = [...sheet.container.querySelectorAll('[role="checkbox"]')].map((el) => el.id);

    expect(sidebarIds.length).toBeGreaterThan(0);
    expect(sidebarIds.every((id) => id.startsWith("sidebar-"))).toBe(true);
    expect(sheetIds.every((id) => id.startsWith("sheet-"))).toBe(true);
    expect(sidebarIds.some((id) => sheetIds.includes(id))).toBe(false);
  });
});

describe("FilterPanel active state", () => {
  it("hides the count and Clear all when nothing is selected", async () => {
    const { container } = await renderPanel({});

    expect(container.textContent).not.toContain("active");
    expect(container.textContent).not.toContain("Clear all");
  });

  it("counts selections and reveals Clear all", async () => {
    const onClear = vi.fn();
    const { container } = await renderPanel({
      filters: { ...DEFAULT_FILTERS, track: ["core"], eligibility: ["unclear"] },
      onClear,
    });

    expect(container.textContent).toContain("2 active");

    const clear = [...container.querySelectorAll("button")].find(
      (b) => b.textContent === "Clear all"
    );
    await click(clear!);

    expect(onClear).toHaveBeenCalledTimes(1);
  });

  it("marks the selected options as checked", async () => {
    const { container } = await renderPanel({
      filters: { ...DEFAULT_FILTERS, track: ["security"] },
    });

    const security = checkboxFor(container, "Security");
    expect(security.getAttribute("aria-checked") ?? security.getAttribute("data-state")).toBe(
      "true"
    );
  });
});

describe("FilterPanel toggling", () => {
  it.each([
    { label: "Security", key: "track" },
    { label: "SRE", key: "role_type" },
    { label: "Africa Onsite", key: "location_type" },
    { label: "Open worldwide", key: "eligibility" },
  ] as const)("adds $label to $key and resets to page 1", async ({ label, key }) => {
    const onChange = vi.fn();
    const { container } = await renderPanel({ onChange });

    await click(checkboxFor(container, label));

    expect(onChange).toHaveBeenCalledWith({ [key]: [expect.any(String)], page: 1 });
    const patch = onChange.mock.calls[0][0] as Partial<JobFilters>;
    expect(patch[key]).toHaveLength(1);
  });

  it("removes a value that is already selected", async () => {
    const onChange = vi.fn();
    const { container } = await renderPanel({
      filters: { ...DEFAULT_FILTERS, track: ["core"] },
      onChange,
    });

    await click(checkboxFor(container, "Core (DevOps, SRE, Cloud)"));

    expect(onChange).toHaveBeenCalledWith({ track: [], page: 1 });
  });
});
