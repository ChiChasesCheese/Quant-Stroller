import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  build: {
    // Perspective's inline WASM builds use top-level await (ES2022);
    // vite's default es2020 target rejects them at transpile time.
    target: "es2022",
  },
  optimizeDeps: {
    // Same ES2022 requirement applies to the DEV server's esbuild prebundle —
    // without this `vite dev` dies on Perspective's top-level await (build was fine).
    esbuildOptions: { target: "es2022" },
  },
  server: {
    proxy: {
      "/api": "http://localhost:8000",
    },
  },
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
  },
});
