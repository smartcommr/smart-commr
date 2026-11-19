import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vitest/config";

/**
 * Unit tests for the **shared** frontend surface (W-NFR-007): the design-system
 * primitives every feature renders through, and the API client every feature
 * calls through. Feature screens are covered end-to-end by Playwright instead —
 * mounting a page whose data comes from six services proves less than driving it.
 */
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    coverage: {
      provider: "v8",
      include: ["src/components/ui/**", "src/lib/**"],
      reporter: ["text-summary"],
    },
  },
});
