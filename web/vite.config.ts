/// <reference types="vitest/config" />
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Every backend prefix the SPA talks to. Keep in sync with knowledge/main.py routers.
const API_PREFIXES = [
  "/api",
  "/auth",
  "/health",
  "/kbs",
  "/service",
  "/service-principals",
  "/tasks",
  "/warehouse",
  "/ops",
  "/memory",
  "/analysis-runs",
  "/docs",
  "/openapi.json",
];
const BACKEND = process.env.KNOWLEDGE_API_URL ?? "http://127.0.0.1:8002";
// These console routes share prefixes with the API. Serve the SPA on document navigation.
const CONSOLE_PATH = /^\/(?:warehouse|ops|kbs(?:\/\d+(?:\/(?:overview|assets|production|ontology|search|release))?)?)\/?$/;

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
  server: {
    port: 5113,
    strictPort: true,
    allowedHosts: ["knowledge.tidukongjian.com", "test-knowledge.tidukongjian.com"],
    proxy: Object.fromEntries(API_PREFIXES.map((prefix) => [prefix, {
      target: BACKEND,
      bypass(request) {
        const path = request.url?.split("?", 1)[0] ?? "";
        if (request.method === "GET" && request.headers.accept?.includes("text/html") && CONSOLE_PATH.test(path)) {
          return "/index.html";
        }
      },
    } as import("vite").ProxyOptions])),
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
    alias: {
      // web3-bs publishes only a `module` entry (no main/exports); Vite's build resolves
      // it but Node-style test resolution does not, so point tests at the ESM bundle.
      "@yeying-community/web3-bs": fileURLToPath(new URL("./node_modules/@yeying-community/web3-bs/dist/web3-bs.esm.js", import.meta.url)),
    },
  },
});
