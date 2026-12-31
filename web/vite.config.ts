import { resolve } from "node:path"
import tailwindcss from "@tailwindcss/vite"
import { tanstackRouter } from "@tanstack/router-plugin/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vitest/config"

// Static SPA (ADR-0005): `vite build` emits plain files; runtime settings come
// from public/config.json, replaced per environment at deploy time.
export default defineConfig({
  plugins: [
    // Must run before the React plugin so generated routes are transformed.
    // Tests may sit next to the routes they cover; they are not routes.
    tanstackRouter({
      target: "react",
      autoCodeSplitting: true,
      routeFileIgnorePattern: "\\.test\\.tsx?$",
    }),
    react(),
    tailwindcss(),
  ],
  resolve: {
    alias: {
      "@": resolve(import.meta.dirname, "./src"),
    },
  },
  test: {
    environment: "jsdom",
    // e2e/ holds Playwright tests (pnpm test:e2e), which Vitest must not run.
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test-setup.ts"],
  },
})
