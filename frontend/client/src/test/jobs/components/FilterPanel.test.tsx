import { afterEach, describe, expect, it, vi } from "vitest";

import { FilterPanel } from "@/components/jobs/FilterPanel";
import { DEFAULT_FILTERS } from "@/lib/jobFilters";
import type { JobFilters, JobsFacets } from "@/lib/jobsApi";
import { chooseOption, cleanupMounted, click, mount, text } from "@/test/reactHarness";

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
  it("renders all filter groups, with roles taken from facets", async () => {
    const { container } = await renderPanel({
      facets: { role_type: { "Cloud Engineer": 2, "AI/ML Engineer": 1 } },
    });
    const rendered = text(container);

    for (const group of [
      "Track",
      "Role type",
      "Location",
      "Who can apply",
      "Experience",
      "Posted within",
    ]) {
      expect(rendered).toContain(group);
    }
    expect(rendered).toContain("Cloud Engineer");
    expect(rendered).toContain("AI/ML Engineer");
  });

  it("hides the role group entirely when there are no options", async () => {
    const { container } = await renderPanel({});
    expect(text(container)).not.toContain("Role type");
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

  it("offers Restricted as an explicit, unchecked-by-default option", async () => {
    const { container } = await renderPanel({});
    const restricted = checkboxFor(container, "Restricted (not open to Africa)");
    expect(restricted).toBeTruthy();
    expect(restricted.getAttribute("aria-checked") ?? restricted.getAttribute("data-state")).toBe(
      "false"
    );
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

describe("FilterPanel role cap", () => {
  it("disables unchecked role boxes once 10 are selected, leaving other groups alone", async () => {
    const selected = Array.from({ length: 10 }, (_, i) => `R${String(i + 1).padStart(2, "0")}`);
    const facets: JobsFacets = {
      role_type: { ...Object.fromEntries(selected.map((role) => [role, 1])), R11: 1 },
    };
    const onChange = vi.fn();
    const { container } = await renderPanel({
      filters: { ...DEFAULT_FILTERS, role_type: selected },
      facets,
      onChange,
    });

    const extra = checkboxFor(container, "R11");
    expect(extra.getAttribute("data-disabled")).toBe("");
    expect(extra.getAttribute("title")).toContain("10");

    // Selected boxes stay enabled so they can still be unchecked.
    const first = checkboxFor(container, "R01");
    expect(first.getAttribute("data-disabled")).toBeNull();

    // The cap applies only to roles: every other checkbox group is unchanged.
    const security = checkboxFor(container, "Security");
    expect(security.getAttribute("data-disabled")).toBeNull();
    await click(security);
    expect(onChange).toHaveBeenCalledWith({ track: ["security"], page: 1 });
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
    const { container } = await renderPanel({
      onChange,
      facets: { role_type: { SRE: 1 } },
    });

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

describe("FilterPanel selects", () => {
  it.each([
    { title: "experience", key: "experience", value: "lead", label: "Lead" },
    { title: "posted-within", key: "posted_within", value: "30d", label: "Last 30 days" },
  ] as const)(
    "renders the $title select and applies changes",
    async ({ title, key, value, label }) => {
      const onChange = vi.fn();
      const { container } = await renderPanel({ onChange });
      const select = container.querySelector(`select#sidebar-${title}`) as HTMLSelectElement;

      expect(select).toBeTruthy();
      expect(select.options[0].text).toBe("Any");
      expect([...select.options].some((o) => o.text === label)).toBe(true);

      await chooseOption(select, value);
      expect(onChange).toHaveBeenCalledWith({ [key]: value, page: 1 });
    }
  );

  it("namespaces select ids so sidebar and sheet can coexist", async () => {
    const sidebar = await renderPanel({ idPrefix: "sidebar-" });
    const sheet = await renderPanel({ idPrefix: "sheet-" });

    const sidebarIds = [...sidebar.container.querySelectorAll("select")].map((el) => el.id);
    const sheetIds = [...sheet.container.querySelectorAll("select")].map((el) => el.id);

    expect(sidebarIds).toEqual(["sidebar-experience", "sidebar-posted-within"]);
    expect(sheetIds).toEqual(["sheet-experience", "sheet-posted-within"]);
  });
});

describe("FilterPanel accessibility", () => {
  it("reads a facet count with its unit instead of a bare number", async () => {
    const { container } = await renderPanel({
      facets: { track: { core: 7, security: 1 } },
    });
    const row = (label: string) =>
      [...container.querySelectorAll("label")].find((l) => (l.textContent ?? "").includes(label));

    expect(row("Core (DevOps, SRE, Cloud)")?.querySelector(".sr-only")?.textContent).toBe(" roles");
    expect(row("Security")?.querySelector(".sr-only")?.textContent).toBe(" role");
  });
});
