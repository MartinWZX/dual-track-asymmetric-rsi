import { expect, test, type Page } from "@playwright/test";

function requireE2EToken(): string {
  const token = (process.env.E2E_API_TOKEN ?? "").trim();
  if (!token) {
    throw new Error("E2E_API_TOKEN environment variable is required for Playwright E2E.");
  }
  return token;
}

function attachRuntimeWatchers(page: Page): {
  assertClean: () => void;
} {
  const pageErrors: string[] = [];
  const unexpected500s: string[] = [];

  page.on("pageerror", (err) => {
    pageErrors.push(err.message);
  });
  page.on("response", (resp) => {
    if (resp.status() >= 500) {
      unexpected500s.push(`${resp.status()} ${resp.url()}`);
    }
  });

  return {
    assertClean: () => {
      expect(pageErrors, `Uncaught pageerrors: ${pageErrors.join("; ")}`).toEqual([]);
      expect(unexpected500s, `Unexpected HTTP 5xx: ${unexpected500s.join("; ")}`).toEqual([]);
    },
  };
}

async function unlockConsole(page: Page, token: string): Promise<void> {
  await page.goto("/");
  await expect(page.getByTestId("auth-modal")).toBeVisible();
  await page.getByTestId("auth-token-input").fill(token);
  await page.getByTestId("auth-submit-btn").click();
  await expect(page.getByTestId("auth-modal")).toBeHidden();
  await expect(page.getByTestId("page-overview")).toBeVisible();
}

test.describe.serial("Dual-Track RSI Observatory Full-Button E2E Matrix", () => {
  test("1. Auth Lockscreen & 401 Rejection without retry storm", async ({ page }) => {
    const watchers = attachRuntimeWatchers(page);
    const token = requireE2EToken();

    let configCalls = 0;
    page.on("request", (req) => {
      if (req.url().endsWith("/api/v1/config")) {
        configCalls += 1;
      }
    });

    await page.goto("/");
    await expect(page.getByTestId("auth-modal")).toBeVisible();

    // Wrong token -> 401, stays locked, zero retry storm
    await page.getByTestId("auth-token-input").fill("invalid-token-redteam");
    const badRespPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/config") && r.request().method() === "GET"
    );
    await page.getByTestId("auth-submit-btn").click();
    const badResp = await badRespPromise;
    expect(badResp.status()).toBe(401);
    await expect(page.getByTestId("error-banner")).toContainText("401");
    await expect(page.getByTestId("auth-modal")).toBeVisible();
    await page.waitForTimeout(300);
    expect(configCalls).toBe(1);

    // Valid token -> 200 and enters dashboard
    await page.getByTestId("auth-token-input").fill(token);
    const okRespPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/config") && r.status() === 200
    );
    await page.getByTestId("auth-submit-btn").click();
    await okRespPromise;
    await expect(page.getByTestId("auth-modal")).toBeHidden();
    await expect(page.getByTestId("page-overview")).toBeVisible();

    watchers.assertClean();
  });

  test("2 & 3. Global Shell Controls, Manifest Verify & Overview Page", async ({ page }) => {
    const watchers = attachRuntimeWatchers(page);
    await unlockConsole(page, requireE2EToken());

    // Theme toggle dark <-> light <-> dark
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.getByTestId("btn-theme-toggle").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await page.getByTestId("btn-theme-toggle").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

    // Sidebar collapse / expand
    await expect(page.getByTestId("app-sidebar")).toHaveCSS("width", "224px");
    await page.getByTestId("sidebar-toggle").click();
    await expect(page.getByTestId("app-sidebar")).toHaveCSS("width", "64px");
    await page.getByTestId("sidebar-toggle").click();
    await expect(page.getByTestId("app-sidebar")).toHaveCSS("width", "224px");

    // Click all 6 nav routes
    const routeChecks: Array<[string, string, string]> = [
      ["nav-tracks", "Tracks Studio", "page-tracks"],
      ["nav-pareto", "Pareto & Ledger", "page-pareto"],
      ["nav-meta", "Meta & Harness", "page-meta"],
      ["nav-knowledge", "Knowledge", "page-knowledge"],
      ["nav-jobs", "Jobs & Stream", "page-jobs"],
      ["nav-overview", "Overview", "page-overview"],
    ];
    for (const [navId, breadcrumb, pageId] of routeChecks) {
      await page.getByTestId(navId).click();
      await expect(page.getByTestId("topbar-breadcrumb")).toHaveText(breadcrumb);
      await expect(page.getByTestId(pageId)).toBeVisible();
    }

    // Manual eval_readonly manifest verify
    const verifyPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/manifest/verify") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-reverify-manifest").click();
    const verifyResp = await verifyPromise;
    expect(verifyResp.status()).toBe(200);
    await expect(page.getByTestId("manifest-shield-badge")).toContainText("VERIFIED");

    // Overview KPIs, four-loop matrix, redacted config posture (zero NaN/undefined)
    for (const tid of [
      "kpi-knowledge",
      "kpi-experiments",
      "kpi-meta-fsm",
      "kpi-jobs",
      "four-loop-matrix",
      "overview-config-posture",
    ]) {
      const box = page.getByTestId(tid);
      await expect(box).toBeVisible();
      const text = await box.innerText();
      expect(text).not.toContain("NaN");
      expect(text).not.toContain("undefined");
    }

    // Quick-jump navigation buttons
    await page.getByTestId("quick-nav-tracks").click();
    await expect(page.getByTestId("page-tracks")).toBeVisible();
    await page.getByTestId("nav-overview").click();
    await page.getByTestId("quick-nav-pareto").click();
    await expect(page.getByTestId("page-pareto")).toBeVisible();
    await page.getByTestId("nav-overview").click();
    await page.getByTestId("quick-nav-meta").click();
    await expect(page.getByTestId("page-meta")).toBeVisible();

    watchers.assertClean();
  });

  test("4. Knowledge Ingest Quarantine & Hyphenated FTS5 Search", async ({ page }) => {
    const watchers = attachRuntimeWatchers(page);
    await unlockConsole(page, requireE2EToken());

    await page.getByTestId("nav-knowledge").click();
    await expect(page.getByTestId("page-knowledge")).toBeVisible();

    const dropCheckbox = page.getByTestId("checkbox-drop-post-cutoff");
    await dropCheckbox.check();
    await expect(dropCheckbox).toBeChecked();

    const ingestRespPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/knowledge/ingest") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-knowledge-ingest").click();
    const ingestResp = await ingestRespPromise;
    expect(ingestResp.status()).toBe(202);

    await expect(page.getByTestId("sse-drawer-events")).toBeVisible();
    const banner = page.getByTestId("ingest-quarantine-banner");
    await expect(banner).toContainText("succeeded");
    await expect(banner).toContainText(/quarantined_post_cutoff_count=[1-9]\d*/);

    // Quick failure slice tag + hyphenated query (zero FTS5 syntax error)
    await page.getByTestId("knowledge-tag-reasoning").click();
    const hyphenRespPromise = page.waitForResponse(
      (r) => r.url().includes("/api/v1/knowledge/search") && r.status() === 200
    );
    await page.getByTestId("knowledge-search-input").fill("multi-hop-cot");
    await page.getByTestId("btn-knowledge-search").click();
    const hyphenResp = await hyphenRespPromise;
    expect(hyphenResp.status()).toBe(200);

    // Search a present term to verify redacted triplet cards render
    await page.getByTestId("knowledge-search-input").fill("reasoning");
    await page.getByTestId("btn-knowledge-search").click();
    await expect(page.getByTestId("knowledge-triplet-list")).toBeVisible();

    watchers.assertClean();
  });

  test("5 & 6. Tracks Studio Switch, Baseline, Diagnostics, 409 Lock, F5 Reload SSE Resume & Cancel", async ({
    page,
  }) => {
    const watchers = attachRuntimeWatchers(page);
    await unlockConsole(page, requireE2EToken());

    await page.getByTestId("nav-tracks").click();
    await expect(page.getByTestId("page-tracks")).toBeVisible();

    // Switch Track B -> Track A
    await page.getByTestId("track-switch-track_b").click();
    await expect(page.getByTestId("track-benchmark-select")).toContainText("ci_mock_b");
    await page.getByTestId("track-switch-track_a").click();
    await expect(page.getByTestId("track-benchmark-select")).toContainText("ci_mock_a");

    // Select ci_mock_a & run frozen baseline (mock)
    await page.getByTestId("track-benchmark-select").selectOption("ci_mock_a");
    const basePromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/tracks/track_a/baseline") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-run-baseline").click();
    const baseResp = await basePromise;
    expect(baseResp.status()).toBe(202);
    await expect(page.getByTestId("sse-drawer")).toContainText("succeeded");

    // Expand Diagnostics
    await page.getByTestId("btn-toggle-diagnostics").click();
    await expect(page.getByTestId("track-launcher")).toContainText("tracks.track_a_llm.runner");

    // Scenario 6: Start long-running mock evolution (6 rounds * 1000ms) -> 409 lock -> F5 reload -> Cancel
    await page.getByTestId("track-rounds-input").fill("6");
    await page.getByTestId("track-mock-delay").fill("1000");

    const runPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/tracks/track_a/run") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-run-evolution").click();
    const runResp = await runPromise;
    expect(runResp.status()).toBe(202);

    await expect(page.getByTestId("sse-drawer-events")).toBeVisible();
    await expect(page.getByTestId("lock-pill-track_a")).toContainText("LOCKED");

    // Second click on same track returns 409 conflict banner
    const conflictPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/tracks/track_a/run") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-run-evolution").click();
    const conflictResp = await conflictPromise;
    expect(conflictResp.status()).toBe(409);
    await expect(page.getByTestId("conflict-lock-banner")).toBeVisible();
    await expect(page.getByTestId("btn-jump-active-job")).toBeVisible();

    // Switch route -> drawer stays alive
    await page.getByTestId("nav-overview").click();
    await expect(page.getByTestId("sse-drawer-events")).toBeVisible();

    // Wait for at least 1 event frame before reload so Last-Event-ID is populated
    await expect(page.getByTestId("sse-drawer")).toContainText(/seq=[1-9]\d*/);
    const preReloadEventsText = await page.getByTestId("sse-drawer-events").innerText();
    expect(preReloadEventsText.length).toBeGreaterThan(0);

    // Real F5 reload -> resumes SSE with Last-Event-ID and preserves log history
    const sseResumeReqPromise = page.waitForRequest((req) => {
      return (
        req.url().includes("/api/v1/jobs/") &&
        req.url().includes("/events") &&
        Boolean(req.headers()["last-event-id"])
      );
    });
    await page.reload();
    await expect(page.getByTestId("auth-modal")).toBeHidden();
    const resumeReq = await sseResumeReqPromise;
    expect(Number(resumeReq.headers()["last-event-id"])).toBeGreaterThanOrEqual(1);
    await expect(page.getByTestId("sse-drawer-events")).toBeVisible();

    // Cancel active job & verify lock releases
    const cancelBtn = page.getByTestId("sse-drawer-cancel");
    await expect(cancelBtn).toBeVisible();
    const cancelRespPromise = page.waitForResponse(
      (r) => r.url().includes("/cancel") && r.request().method() === "POST"
    );
    await cancelBtn.click();
    const cancelResp = await cancelRespPromise;
    expect(cancelResp.status()).toBe(200);
    await expect(page.getByTestId("sse-drawer")).toContainText("cancelled");
    await expect(page.getByTestId("lock-pill-track_a")).not.toContainText("LOCKED");

    watchers.assertClean();
  });

  test("7. LIVE Double Confirmation Guard & Safe Redacted Error", async ({ page }) => {
    const watchers = attachRuntimeWatchers(page);
    await unlockConsole(page, requireE2EToken());

    await page.getByTestId("nav-tracks").click();
    await page.getByTestId("mode-switch-live").click();
    await expect(page.getByTestId("live-danger-modal")).toBeVisible();

    // Zero budget or missing phrase keeps confirm button disabled & sends 0 requests
    let runCalls = 0;
    page.on("request", (req) => {
      if (req.url().endsWith("/api/v1/tracks/track_a/run")) {
        runCalls += 1;
      }
    });

    await page.getByTestId("live-budget-input").fill("0");
    await page.getByTestId("live-confirm-text-input").fill("CONFIRM LIVE");
    await expect(page.getByTestId("live-confirm-submit")).toBeDisabled();
    expect(runCalls).toBe(0);

    await page.getByTestId("live-budget-input").fill("0.5");
    await expect(page.getByTestId("live-confirm-submit")).toBeEnabled();
    await page.getByTestId("live-confirm-submit").click();
    await expect(page.getByTestId("live-danger-modal")).toBeHidden();
    await expect(page.getByTestId("mode-switch-live")).toContainText("LIVE ($0.50)");

    await page.getByTestId("track-rounds-input").fill("1");
    const liveReqPromise = page.waitForRequest(
      (req) => req.url().endsWith("/api/v1/tracks/track_a/run") && req.method() === "POST"
    );
    await page.getByTestId("btn-run-evolution").click();
    const liveReq = await liveReqPromise;
    const body = liveReq.postDataJSON() as Record<string, unknown>;
    expect(body.confirm_live).toBe(true);
    expect(body.run_budget_usd).toBe(0.5);
    expect(body.mock).toBe(false);

    // Isolated backend safely returns redacted job error without keys; UI shows error code + copy button
    await expect(page.getByTestId("sse-drawer-job-error")).toBeVisible();
    await expect(page.getByTestId("sse-drawer-job-error")).toContainText("TRACK_RUN_FAILED");
    await expect(
      page.getByTestId("sse-drawer-job-error").getByTestId("btn-copy-request-id")
    ).toBeVisible();

    await page.getByTestId("mode-switch-mock").click();
    watchers.assertClean();
  });

  test("8. Pareto & Ledger Scatter, Cost SVG, Filters, Detail Drawer & Pagination", async ({
    page,
  }) => {
    const watchers = attachRuntimeWatchers(page);
    await unlockConsole(page, requireE2EToken());

    // Create >= 2 valid mock evolution experiments first
    await page.getByTestId("nav-tracks").click();
    await page.getByTestId("track-rounds-input").fill("2");
    await page.getByTestId("track-mock-delay").fill("0");
    const runPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/tracks/track_a/run") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-run-evolution").click();
    expect((await runPromise).status()).toBe(202);
    await expect(page.getByTestId("sse-drawer")).toContainText("succeeded");

    await page.getByTestId("nav-pareto").click();
    await expect(page.getByTestId("page-pareto")).toBeVisible();

    // Filters
    await page.getByTestId("filter-track").selectOption("track_a");
    await page.getByTestId("filter-benchmark").selectOption("ci_mock_a");
    await page.getByTestId("filter-valid-only").check();
    await page.getByTestId("filter-ab-arm").selectOption("");

    // SVG charts rendered non-empty
    const paretoSvg = page.getByTestId("pareto-chart").locator("svg").first();
    await expect(paretoSvg).toBeVisible();
    expect((await paretoSvg.boundingBox())?.width ?? 0).toBeGreaterThan(50);

    const costSvg = page.getByTestId("cost-chart").locator("svg").first();
    await expect(costSvg).toBeVisible();
    expect((await costSvg.boundingBox())?.width ?? 0).toBeGreaterThan(50);

    // Click experiment row -> Detail Drawer with error buckets + 4-tuple copy
    const firstRow = page.locator('[data-testid^="exp-row-"]').first();
    await expect(firstRow).toBeVisible();
    await firstRow.click();

    const drawer = page.getByTestId("experiment-detail-drawer");
    await expect(drawer).toBeVisible();
    await expect(drawer).toContainText("Error Buckets");
    await expect(drawer.getByTestId("btn-copy-repro")).toBeVisible();
    await drawer.getByTestId("btn-copy-repro").click();
    await drawer.getByTestId("btn-close-exp-drawer").click();
    await expect(drawer).toBeHidden();

    // Pagination buttons present
    await expect(page.getByTestId("ledger-prev-page")).toBeVisible();
    await expect(page.getByTestId("ledger-next-page")).toBeVisible();

    watchers.assertClean();
  });

  test("9. Meta & Harness FSM Transitions, Anchored OLS SVG & Harness Viewer", async ({ page }) => {
    const watchers = attachRuntimeWatchers(page);
    await unlockConsole(page, requireE2EToken());

    await page.getByTestId("nav-meta").click();
    await expect(page.getByTestId("page-meta")).toBeVisible();

    await page.getByTestId("meta-track-track_a").click();
    await expect(page.getByTestId("meta-fsm-banner")).toContainText("IDLE");
    await page.getByTestId("meta-track-track_b").click();
    await expect(page.getByTestId("meta-fsm-banner")).toContainText("IDLE");
    await expect(page.getByTestId("btn-meta-evaluate")).toBeDisabled();
    await expect(page.getByTestId("btn-open-propose")).toBeEnabled();

    const olsSvg = page.getByTestId("ols-slope-chart").locator("svg").first();
    await expect(olsSvg).toBeVisible();
    expect((await olsSvg.boundingBox())?.width ?? 0).toBeGreaterThan(50);

    // Propose candidate harness revision on track_b -> transitions IDLE -> PENDING_AB_EVAL
    await page.getByTestId("btn-open-propose").click();
    await expect(page.getByTestId("meta-propose-modal")).toBeVisible();
    await page.getByTestId("propose-rationale-input").fill("E2E outer harness candidate");
    const currentText = await page.getByTestId("propose-content-textarea").inputValue();
    await page.getByTestId("propose-content-textarea").fill(`${currentText}\n# e2e candidate`);

    const proposeRespPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/meta/propose") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-submit-propose").click();
    expect((await proposeRespPromise).status()).toBe(200);
    await expect(page.getByTestId("meta-fsm-banner")).toContainText("PENDING_AB_EVAL");
    await expect(page.getByTestId("btn-open-propose")).toBeDisabled();
    await expect(page.getByTestId("btn-meta-evaluate")).toBeEnabled();

    // Click Evaluate Pending A/B -> real response & state refresh
    const evalRespPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/meta/evaluate") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-meta-evaluate").click();
    expect((await evalRespPromise).status()).toBe(200);
    await expect(page.getByTestId("meta-evaluate-result")).toBeVisible();
    await expect(page.getByTestId("meta-evaluate-result")).toContainText("PENDING_AB_EVAL");

    // Harness file tree & ref selector (switch to cand ref and verify updated line-numbered code)
    const harnessFiles = page.locator('[data-testid^="harness-file-"]');
    const fileCount = await harnessFiles.count();
    expect(fileCount).toBeGreaterThan(0);
    await harnessFiles.first().click();
    await expect(page.getByTestId("harness-code-viewer")).not.toBeEmpty();

    const refSelect = page.getByTestId("harness-ref-select");
    const candValue = await refSelect.evaluate((el) => {
      const sel = el as HTMLSelectElement;
      const opt = Array.from(sel.options).find((o) => o.text.startsWith("cand "));
      return opt ? opt.value : "";
    });
    expect(candValue.length).toBeGreaterThan(0);
    const harnessRespPromise = page.waitForResponse(
      (r) => r.url().includes("/api/v1/meta/harness/track_b") && r.status() === 200
    );
    await refSelect.selectOption(candValue);
    expect((await harnessRespPromise).status()).toBe(200);
    await expect(page.getByTestId("harness-code-viewer")).toContainText("# e2e candidate");

    watchers.assertClean();
  });

  test("10. Jobs & Stream Terminal Filters, Tabs, Auto-scroll & Lock Credentials", async ({
    page,
  }) => {
    const watchers = attachRuntimeWatchers(page);
    await unlockConsole(page, requireE2EToken());

    await page.getByTestId("nav-jobs").click();
    await expect(page.getByTestId("page-jobs")).toBeVisible();

    // Status filter tabs
    for (const tab of ["ALL", "succeeded", "cancelled", "failed", "ALL"] as const) {
      await page.getByTestId(`jobs-filter-${tab}`).click();
    }

    // Select a historical succeeded job
    await page.getByTestId("jobs-filter-succeeded").click();
    const firstJob = page.locator('[data-testid^="job-queue-item-"]').first();
    await expect(firstJob).toBeVisible();
    await firstJob.click();

    // Toggle Structured Result / Live Terminal tabs
    await page.getByTestId("job-tab-result").click();
    await expect(page.getByTestId("job-structured-result")).toBeVisible();
    await page.getByTestId("job-tab-terminal").click();
    await expect(page.getByTestId("job-terminal-output")).toBeVisible();

    // Keyword filter & autoscroll toggle
    await page.getByTestId("job-log-filter-input").fill("succeeded");
    await expect(page.getByTestId("job-terminal-output")).toContainText("succeeded");
    await page.getByTestId("job-log-filter-input").fill("");

    await page.getByTestId("btn-job-autoscroll").click();
    await expect(page.getByTestId("btn-job-autoscroll")).toContainText("OFF");
    await page.getByTestId("btn-job-autoscroll").click();
    await expect(page.getByTestId("btn-job-autoscroll")).toContainText("ON");

    // Lock / Clear Credentials -> sessionStorage cleared & AuthModal returns
    await page.getByTestId("btn-lock-session").click();
    await expect(page.getByTestId("auth-modal")).toBeVisible();
    const storedToken = await page.evaluate(() => window.sessionStorage.getItem("rsi_api_token"));
    expect(storedToken).toBeNull();

    watchers.assertClean();
  });
});
