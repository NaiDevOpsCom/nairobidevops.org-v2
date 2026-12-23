import { afterEach, describe, expect, it, vi } from "vitest";

import { Pagination } from "@/components/jobs/Pagination";
import { cleanupMounted, click, mount } from "@/test/reactHarness";

afterEach(async () => {
  await cleanupMounted();
});

function pageButtons(container: ParentNode): HTMLButtonElement[] {
  return [...container.querySelectorAll("button")];
}

function labelled(container: ParentNode, label: string): HTMLButtonElement | undefined {
  return pageButtons(container).find((b) => (b.textContent ?? "").trim() === label);
}

describe("Pagination", () => {
  it.each([0, 1, -1])("renders nothing when totalPages is %i", async (totalPages) => {
    const { container } = await mount(
      <Pagination page={1} totalPages={totalPages} onPage={() => undefined} />
    );
    expect(container.querySelector("nav")).toBeNull();
  });

  it("renders a five-page window on the first page with Prev disabled", async () => {
    const { container } = await mount(
      <Pagination page={1} totalPages={10} onPage={() => undefined} />
    );

    const numbers = pageButtons(container)
      .map((b) => (b.textContent ?? "").trim())
      .filter((t) => /^\d+$/.test(t));
    expect(numbers).toEqual(["1", "2", "3", "4", "5", "10"]);
    expect(
      [...container.querySelectorAll("span")].filter((s) => s.textContent === "…")
    ).toHaveLength(1);
    expect(labelled(container, "← Prev")?.disabled).toBe(true);
    expect(labelled(container, "Next →")?.disabled).toBe(false);
  });

  it("centres the window and shows both ellipses in the middle", async () => {
    const { container } = await mount(
      <Pagination page={5} totalPages={10} onPage={() => undefined} />
    );

    const numbers = pageButtons(container)
      .map((b) => (b.textContent ?? "").trim())
      .filter((t) => /^\d+$/.test(t));
    expect(numbers).toEqual(["1", "3", "4", "5", "6", "7", "10"]);
    expect(
      [...container.querySelectorAll("span")].filter((s) => s.textContent === "…")
    ).toHaveLength(2);
    expect(container.querySelector('[aria-current="page"]')?.textContent).toBe("5");
  });

  it("disables Next on the last page and keeps a leading page 1 link", async () => {
    const { container } = await mount(
      <Pagination page={10} totalPages={10} onPage={() => undefined} />
    );

    const numbers = pageButtons(container)
      .map((b) => (b.textContent ?? "").trim())
      .filter((t) => /^\d+$/.test(t));
    expect(numbers).toEqual(["1", "6", "7", "8", "9", "10"]);
    expect(labelled(container, "Next →")?.disabled).toBe(true);
  });

  it.each([
    { target: "3", expected: 3 },
    { target: "Next →", expected: 4 },
    { target: "← Prev", expected: 2 },
  ])("calls onPage($expected) when $target is clicked", async ({ target, expected }) => {
    const onPage = vi.fn();
    const { container } = await mount(<Pagination page={3} totalPages={10} onPage={onPage} />);

    await click(labelled(container, target)!);

    expect(onPage).toHaveBeenCalledWith(expected);
  });

  it("jumps to the last page from the trailing link", async () => {
    const onPage = vi.fn();
    const { container } = await mount(<Pagination page={2} totalPages={10} onPage={onPage} />);

    await click(labelled(container, "10")!);

    expect(onPage).toHaveBeenCalledWith(10);
  });

  it("jumps back to the first page from the leading link", async () => {
    const onPage = vi.fn();
    const { container } = await mount(<Pagination page={7} totalPages={10} onPage={onPage} />);

    // The window starts at 5, so page 1 is only reachable through the leading link.
    expect(labelled(container, "1")).toBeDefined();
    await click(labelled(container, "1")!);

    expect(onPage).toHaveBeenCalledWith(1);
  });
});

describe("Pagination accessibility", () => {
  it("announces page numbers as pages and marks the current one", async () => {
    const { container } = await mount(
      <Pagination page={6} totalPages={12} onPage={() => undefined} />
    );

    const numbered = pageButtons(container).filter((b) => /^\d+$/.test(b.textContent ?? ""));
    expect(numbered.map((b) => b.getAttribute("aria-label"))).toEqual(
      numbered.map((b) => `Page ${b.textContent}`)
    );
    expect(numbered.filter((b) => b.getAttribute("aria-current") === "page")).toHaveLength(1);
    expect(labelled(container, "6")?.getAttribute("aria-current")).toBe("page");
  });

  it("keeps Prev and Next named by their visible word, with decorative arrows hidden", async () => {
    const { container } = await mount(
      <Pagination page={6} totalPages={12} onPage={() => undefined} />
    );

    for (const [label, word] of [
      ["← Prev", "Prev"],
      ["Next →", "Next"],
    ] as const) {
      const button = labelled(container, label)!;
      // An aria-label that does not contain the visible word breaks voice control (WCAG 2.5.3).
      expect(button.hasAttribute("aria-label")).toBe(false);
      const arrow = button.querySelector('[aria-hidden="true"]');
      expect(arrow?.textContent?.trim()).toMatch(/^[←→]$/);
      arrow?.remove();
      expect(button.textContent?.trim()).toBe(word);
    }
  });

  it("hides the ellipses from assistive technology and lets the row wrap on phones", async () => {
    const { container } = await mount(
      <Pagination page={6} totalPages={12} onPage={() => undefined} />
    );

    const ellipses = [...container.querySelectorAll("span")].filter((s) => s.textContent === "…");
    expect(ellipses).toHaveLength(2);
    expect(ellipses.every((s) => s.getAttribute("aria-hidden") === "true")).toBe(true);
    // Nine buttons are wider than a 360px screen; without wrapping, Next went off-screen.
    expect(container.querySelector("nav")?.className).toContain("flex-wrap");
  });
});
