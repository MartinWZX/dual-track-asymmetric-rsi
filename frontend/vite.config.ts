/// <reference types="vitest/config" />
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

function buildApiProxyConfig(): Record<string, { target: string; changeOrigin: boolean; ws: boolean }> | undefined {
  const target = (process.env.VITE_DEV_PROXY_TARGET ?? "").trim();
  if (!target) {
    return undefined;
  }
  return {
    "/api": {
      target,
      changeOrigin: true,
      ws: false,
    },
  };
}

const apiProxy = buildApiProxyConfig();

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "localhost",
    port: 5173,
    strictPort: false,
    ...(apiProxy ? { proxy: apiProxy } : {}),
  },
  preview: {
    host: "localhost",
    port: 4173,
    strictPort: false,
    ...(apiProxy ? { proxy: apiProxy } : {}),
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./tests/setup.ts"],
    include: ["tests/unit/**/*.test.{ts,tsx}"],
    css: false,
  },
});
