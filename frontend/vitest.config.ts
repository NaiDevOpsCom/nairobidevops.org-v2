import { resolve } from "node:path";

import { defineConfig } from "vitest/config";

// `import.meta.dirname` keeps this config loadable by Vite's native config loader
// (which cannot provide `__dirname`).
const here = import.meta.dirname;

export default defineConfig({
  test: {
    root: "./client",

    // Include both standard test files AND __tests__ directories
    include: ["**/*.{test,spec}.{js,ts,jsx,tsx}", "**/__tests__/**/*.{js,ts,jsx,tsx}"],

    // Test environment for React components
    environment: "jsdom",

    // Enable globals (describe, it, expect without imports)
    globals: true,

    // Coverage configuration
    coverage: {
      provider: "v8",
      reporter: ["lcov", "text", "json", "html"],
      reportsDirectory: "../coverage", // Relative to client/

      // What to include in coverage
      include: ["src/**/*.{js,ts,jsx,tsx}"],

      // What to exclude from coverage
      exclude: [
        "**/node_modules/**",
        "**/__tests__/**",
        "**/test/**",
        "**/tests/**",
        "**/dist/**",
        "**/build/**",
        "**/*.d.ts",
        "**/*.config.{js,ts}",
        "**/types/**",
        "src/main.tsx", // Entry point
        "src/App.tsx", // Main app component (optional)
      ],

      // Coverage thresholds.
      //
      // The bare numbers at the top apply to the whole client. They are a
      // regression floor, not a quality target: the marketing pages, the
      // shadcn/ui primitives and the static `data/` modules predate this
      // suite and have no tests, so the client-wide average stays low on
      // purpose. Lowering these is a review failure.
      //
      // The glob keys below pin the feature that is actually tested here —
      // the jobs board and its API layer — so a regression there fails CI
      // even though the client average would barely move. Raise a number
      // when the real figure rises well above it; never lower it to make a
      // build pass.
      thresholds: {
        statements: 13,
        branches: 20,
        functions: 12,
        lines: 12,

        "src/lib/jobsApi.ts": { statements: 94, branches: 85, functions: 96, lines: 94 },
        "src/lib/jobFilters.ts": { statements: 95, branches: 95, functions: 95, lines: 95 },
        "src/hooks/useJobs.ts": { statements: 85, branches: 80, functions: 80, lines: 90 },
        "src/components/jobs/**": { statements: 96, branches: 93, functions: 96, lines: 96 },
        "src/pages/jobs.tsx": { statements: 96, branches: 95, functions: 96, lines: 96 },
      },
    },
  },

  resolve: {
    alias: {
      "@": resolve(here, "client/src"),
      "@shared": resolve(here, "shared"),
      "@assets": resolve(here, "attached_assets"),
    },
  },
});
