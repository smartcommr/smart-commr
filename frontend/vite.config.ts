import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";

// Build assets under "/static/" so Django serves them from STATICFILES_DIRS
// (frontend/dist). In dev the app runs at the server root ("/") — a "/static/"
// base would make the dev server redirect "/" → "/static/" and leave the router
// (basename "/") with no matching route.
export default defineConfig(({ command }) => ({
  plugins: [react()],
  base: command === "build" ? "/static/" : "/",
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/admin": "http://localhost:8000",
      "/api-auth": "http://localhost:8000",
    },
  },
}));
