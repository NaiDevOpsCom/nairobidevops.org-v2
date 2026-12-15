import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { JobCardSkeleton } from "@/components/jobs/JobCardSkeleton";

describe("JobCardSkeleton", () => {
  it("renders a decorative placeholder with no text for screen readers", () => {
    const markup = renderToStaticMarkup(<JobCardSkeleton />);

    expect(markup).toContain("animate-pulse");
    // A skeleton must not announce fake content.
    expect(markup.replaceAll(/<[^>]*>/g, "")).toBe("");
  });
});
