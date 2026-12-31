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
  build: {
    rollupOptions: {
      output: {
        manualChunks(id: string): string | undefined {
          if (id.includes("node_modules/zrender")) {
            return "vendor-zrender";
          }
          if (id.includes("node_modules/echarts")) {
            return "vendor-echarts";
          }
          if (
            id.includes("node_modules/react") ||
            id.includes("node_modules/@tanstack") ||
            id.includes("node_modules/lucide-react")
          ) {
            return "vendor-ui";
          }
          return undefined;
        },
      },
    },
  },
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
    include: ["tests/**/*.test.{ts,tsx}"],
    css: false,
  },
});
