import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium, defineConfig } from "@playwright/test";

function resolveChromiumExecutable(): string | undefined {
  const envOverride = (process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH ?? "").trim();
  if (envOverride && fs.existsSync(envOverride)) {
    return envOverride;
  }
  try {
    const defaultBin = chromium.executablePath();
    if (defaultBin && fs.existsSync(defaultBin)) {
      return undefined;
    }
  } catch {
    // fall through to cached browser scan
  }

  const cacheRoot = path.join(os.homedir(), ".cache", "ms-playwright");
  if (fs.existsSync(cacheRoot)) {
    const entries = fs
      .readdirSync(cacheRoot, { withFileTypes: true })
      .filter((d) => d.isDirectory() && d.name.startsWith("chromium-"))
      .map((d) => d.name)
      .sort()
      .reverse();
    for (const dirName of entries) {
      for (const rel of ["chrome-linux64/chrome", "chrome-linux/chrome"]) {
        const candidate = path.join(cacheRoot, dirName, rel);
        if (fs.existsSync(candidate)) {
          return candidate;
        }
      }
    }
  }

  for (const sysBin of ["/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/local/bin/google-chrome"]) {
    if (fs.existsSync(sysBin)) {
      return sysBin;
    }
  }
  return undefined;
}

const e2eBaseUrl = (process.env.E2E_BASE_URL ?? "").trim();
if (!e2eBaseUrl) {
  throw new Error("E2E_BASE_URL environment variable is required for Playwright E2E (R-E2E-2).");
}

const resolvedExecutable = resolveChromiumExecutable();

export default defineConfig({
  testDir: "./e2e",
  outputDir: "test-results",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 45_000,
  expect: {
    timeout: 15_000,
  },
  reporter: [["list"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  use: {
    baseURL: e2eBaseUrl,
    headless: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: {
      ...(resolvedExecutable ? { executablePath: resolvedExecutable } : {}),
    },
  },
  projects: [
    {
      name: "chromium",
      use: { browserName: "chromium" },
    },
  ],
});
