import path from "node:path";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

/**
 * Vite plugin that generates sitemap.xml after the build completes.
 * Only runs when isHardened is true (typically production/staging modes).
 */
function sitemapPlugin(enabled: boolean): Plugin {
  return {
    name: "generate-sitemap",
    apply: "build",
    async closeBundle() {
      if (!enabled) return;
      try {
        const { generateSitemap } = await import("./scripts/generate-sitemap.ts");
        await generateSitemap();
      } catch (err) {
        console.error("⚠  Sitemap generation failed:", err);
        // Non-fatal: build succeeds even if sitemap generation fails.
        // The validate-sitemap script will catch this in CI.
      }
    },
  };
}

export default defineConfig(({ mode }) => {
  const branch = process.env.GITHUB_BASE_REF || process.env.GITHUB_REF_NAME || "";

  // PRs into these branches must also get hardened builds: CI sets GITHUB_BASE_REF,
  // and without the match Vite falls back to esbuild, which keeps console calls.
  const isHardenedBranch = [
    "production",
    "staging",
    "main",
    "pre-dev",
    "pre-staging",
    "feat/jobpage01",
  ].includes(branch);
  const isHardenedMode = ["production", "staging"].includes(mode);
  const hasBranchInfo = !!branch;
  const isHardened = isHardenedMode && (!hasBranchInfo || isHardenedBranch);
  // Local backend target; tests override this to use an ephemeral upstream port.
  const backendTarget = process.env.VITE_BACKEND_TARGET?.trim() || "http://127.0.0.1:8000";

  return {
    plugins: [tailwindcss(), react(), sitemapPlugin(isHardened)],
    envDir: path.resolve(import.meta.dirname, "client"), // Load environment variables from .env.staging
    resolve: {
      alias: {
        "@": path.resolve(import.meta.dirname, "client", "src"),
        "@shared": path.resolve(import.meta.dirname, "shared"),
        "@assets": path.resolve(import.meta.dirname, "attached_assets"),
      },
    },
    root: path.resolve(import.meta.dirname, "client"),
    build: {
      outDir: path.resolve(import.meta.dirname, "dist"),
      copyPublicDir: true,
      emptyOutDir: true,
      sourcemap: !isHardened,
      // Use terser for hardened builds (better at removing console)
      minify: isHardened ? "terser" : "esbuild",
      // Terser options for aggressive console/debugger removal
      terserOptions: isHardened
        ? {
            compress: {
              drop_console: true,
              drop_debugger: true,
            },
          }
        : undefined,
      rollupOptions: {
        output: {
          manualChunks(id: string) {
            if (!id.includes("/node_modules/")) return;
            if (
              id.includes("/node_modules/react/") ||
              id.includes("/node_modules/react-dom/") ||
              id.includes("/node_modules/react-router") ||
              id.includes("/node_modules/scheduler/")
            ) {
              return "vendor-react";
            }
            if (id.includes("/node_modules/@radix-ui/")) return "vendor-radix";
            if (id.includes("/node_modules/lucide-react/")) return "vendor-icons";
            if (id.includes("/node_modules/@tanstack/")) return "vendor-query";
            if (id.includes("/node_modules/recharts/") || id.includes("/node_modules/d3-")) {
              return "vendor-charts";
            }
            return "vendor";
          },
        },
        external: [],
      },
    },
    server: {
      fs: {
        strict: true,
        deny: ["**/.*"],
      },
      proxy: {
        // Django backend (Task Plan L3). The key is a regex on purpose: a plain "/job"
        // would also capture "/jobs", the React listing route.
        // Django sees paths WITHOUT /job (as Passenger does on the server); the
        // backend's FORCE_SCRIPT_NAME=/job puts the prefix back on URLs it generates.
        "^/job(/|$)": {
          target: backendTarget,
          changeOrigin: false,
          secure: false,
          rewrite: (path) => path.replace(/^\/job/, ""),
        },
        "/endpoints": {
          target: "http://localhost:8000",
          changeOrigin: false,
          secure: false,
        },
        "/api/luma": {
          target: "https://api.luma.com",
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api\/luma/, ""),
          secure: true,
        },
        "/api": {
          target: "https://nairobidevops.org",
          changeOrigin: true,
          secure: true,
        },
      },
    },
  };
});
