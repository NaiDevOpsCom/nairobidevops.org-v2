import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SourceBanner, StaleBanner } from "@/components/jobs/Banners";
import type { SourceStatus } from "@/lib/jobsApi";
import { cleanupMounted, click, mount } from "@/test/reactHarness";

function source(overrides: Partial<SourceStatus>): SourceStatus {
  return {
    slug: "src",
    name: "Source",
    status: "ok",
    last_success_at: null,
    ...overrides,
  };
}

afterEach(async () => {
  await cleanupMounted();
});

describe("SourceBanner", () => {
  it("renders nothing when there are no sources", () => {
    expect(renderToStaticMarkup(<SourceBanner sources={[]} />)).toBe("");
  });

  it("renders nothing when every source is healthy", () => {
    const markup = renderToStaticMarkup(
      <SourceBanner sources={[source({ name: "Remotive" }), source({ name: "Jobicy" })]} />
    );
    expect(markup).toBe("");
  });

  it("names a single degraded source with singular wording", () => {
    const markup = renderToStaticMarkup(
      <SourceBanner
        sources={[source({ name: "Remotive" }), source({ name: "Jobicy", status: "degraded" })]}
      />
    );
    expect(markup).toContain("Jobicy is temporarily unavailable");
    expect(markup).toContain('role="status"');
    // Healthy sources must not be blamed.
    expect(markup).not.toContain("Remotive");
  });

  it("lists every unhealthy source with plural wording", () => {
    const markup = renderToStaticMarkup(
      <SourceBanner
        sources={[
          source({ name: "Remotive", status: "down" }),
          source({ name: "Jobicy", status: "degraded" }),
        ]}
      />
    );
    expect(markup).toContain("Remotive, Jobicy are temporarily unavailable");
  });
});

describe("StaleBanner", () => {
  it("explains that saved results are on screen", () => {
    const markup = renderToStaticMarkup(<StaleBanner onRetry={() => undefined} />);
    expect(markup).toContain("Showing saved results");
    expect(markup).toContain("Live listings are temporarily unavailable");
  });

  it("calls onRetry when Retry is clicked", async () => {
    const onRetry = vi.fn();
    const { container } = await mount(<StaleBanner onRetry={onRetry} />);

    await click([...container.querySelectorAll("button")].find((b) => b.textContent === "Retry")!);

    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
