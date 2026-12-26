import { expect, test, type Page } from "@playwright/test";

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

async function openConsole(page: Page): Promise<void> {
  await page.goto("/");
  await expect(page.getByTestId("auth-modal")).toHaveCount(0);
  await expect(page.getByTestId("page-overview")).toBeVisible();
}

test.describe.serial("Dual-Track RSI Observatory Full-Button E2E Matrix", () => {
  test("1. Direct Entry Without Login Wall & Health Check", async ({ page }) => {
    const watchers = attachRuntimeWatchers(page);

    const cfgPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/config") && r.request().method() === "GET"
    );
    await page.goto("/");
    const cfgResp = await cfgPromise;
    expect(cfgResp.status()).toBe(200);
    await expect(page.getByTestId("auth-modal")).toHaveCount(0);
    await expect(page.getByTestId("btn-lock-session")).toHaveCount(0);
    await expect(page.getByTestId("page-overview")).toBeVisible();

    watchers.assertClean();
  });

  test("2 & 3. Global Shell Controls, Manifest Verify & Overview Page", async ({ page }) => {
    const watchers = attachRuntimeWatchers(page);
    await openConsole(page);

    // Theme toggle light <-> dark <-> light
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await page.getByTestId("btn-theme-toggle").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.getByTestId("btn-theme-toggle").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");

    // Web-Only badge visible & Locale toggle EN <-> 中文 <-> EN
    await expect(page.getByTestId("web-only-badge")).toHaveText("WEB-ONLY");
    await expect(page.getByTestId("topbar-breadcrumb")).toHaveText("Overview");
    await page.getByTestId("btn-locale-toggle").click();
    await expect(page.getByTestId("topbar-breadcrumb")).toHaveText("总览");
    await expect(page.getByTestId("web-only-badge")).toHaveText("仅限网页端");
    await page.getByTestId("btn-locale-toggle").click();
    await expect(page.getByTestId("topbar-breadcrumb")).toHaveText("Overview");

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
      ["nav-meta", "Outer Coordinator", "page-meta"],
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
    await openConsole(page);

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
    await openConsole(page);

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

    // External GitHub Training Repos panel visible (Qwen template on track_a)
    await expect(page.getByTestId("external-repos-panel")).toBeVisible();
    await expect(
      page.getByTestId("external-repo-card-qwen_official_finetune")
    ).toBeVisible();
    const extRunPromise = page.waitForResponse(
      (r) =>
        r.url().endsWith("/api/v1/external-repos/qwen_official_finetune/run") &&
        r.request().method() === "POST"
    );
    await page.getByTestId("btn-run-ext-qwen_official_finetune").click();
    expect((await extRunPromise).status()).toBe(202);
    await expect(page.getByTestId("sse-drawer")).toContainText("succeeded");

    // Expand Diagnostics
    await page.getByTestId("btn-toggle-diagnostics").click();
    await expect(page.getByTestId("track-launcher")).toContainText("tracks.track_a_llm.runner");

    // White-Box Axis File Inspector
    await page.getByTestId("btn-inspect-axis-file-0-0").click();
    await expect(page.getByTestId("axis-file-inspector")).toBeVisible();
    await expect(page.getByTestId("axis-file-inspector")).toContainText("EVOLVE-BLOCK");
    await page.getByTestId("btn-close-axis-inspector").click();
    await expect(page.getByTestId("axis-file-inspector")).toBeHidden();

    // Mount, validate & delete a custom external repo
    await page.getByTestId("btn-open-external-modal").click();
    await expect(page.getByTestId("external-repo-modal")).toBeVisible();
    await page.getByTestId("ext-repo-id-input").fill("e2e_custom_repo");
    await page.getByTestId("ext-display-name-input").fill("E2E Custom Repo");
    await page.getByTestId("btn-modal-validate-ext").click();
    await expect(page.getByTestId("ext-modal-validation-msg")).toContainText("e2e_custom_repo");
    await page.getByTestId("btn-submit-ext-repo").click();
    await expect(page.getByTestId("external-repo-card-e2e_custom_repo")).toBeVisible();
    await page.getByTestId("btn-delete-ext-e2e_custom_repo").click();
    await expect(page.getByTestId("external-repo-card-e2e_custom_repo")).toBeHidden();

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
    await expect(page.getByTestId("page-overview")).toBeVisible();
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
    await openConsole(page);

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

    // Select Web API provider ("openai") so the isolated no-key backend returns instant redacted error
    await page.getByTestId("track-provider-select").selectOption("openai");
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
    await openConsole(page);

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
    await expect(page.getByTestId("tracks-generational-comparison")).toBeVisible();
    await expect(page.getByTestId("generational-comparison-table")).toBeVisible();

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

    const trajSvg = page.getByTestId("generation-trajectory-chart").locator("svg").first();
    await expect(trajSvg).toBeVisible();
    expect((await trajSvg.boundingBox())?.width ?? 0).toBeGreaterThan(50);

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

  test("9. Outer Coordinator (Part 1 Frozen), CLI Presets & Read-Only Harness Viewer", async ({
    page,
  }) => {
    const watchers = attachRuntimeWatchers(page);
    await openConsole(page);

    await page.getByTestId("nav-meta").click();
    await expect(page.getByTestId("page-meta")).toBeVisible();
    await expect(page.getByTestId("outer-frozen-banner")).toBeVisible();
    await expect(page.getByTestId("outer-frozen-banner")).toContainText("PART 1 FROZEN");
    await expect(page.getByTestId("outer-frozen-banner")).toContainText("cli:codex");

    await page.getByTestId("meta-track-track_a").click();
    await expect(page.getByTestId("meta-fsm-banner")).toContainText("IDLE");
    await expect(page.getByTestId("btn-open-propose")).toBeDisabled();
    await expect(page.getByTestId("btn-meta-evaluate")).toBeDisabled();

    await page.getByTestId("meta-track-track_b").click();
    await expect(page.getByTestId("meta-fsm-banner")).toContainText("IDLE");
    await expect(page.getByTestId("btn-open-propose")).toBeDisabled();
    await expect(page.getByTestId("btn-meta-evaluate")).toBeDisabled();

    const olsSvg = page.getByTestId("ols-slope-chart").locator("svg").first();
    await expect(olsSvg).toBeVisible();
    expect((await olsSvg.boundingBox())?.width ?? 0).toBeGreaterThan(50);

    // Read-only Harness file tree & viewer
    const harnessFiles = page.locator('[data-testid^="harness-file-"]');
    await expect(harnessFiles.first()).toBeVisible();
    const fileCount = await harnessFiles.count();
    expect(fileCount).toBeGreaterThan(0);
    await harnessFiles.first().click();
    await expect(page.getByTestId("harness-code-viewer")).not.toBeEmpty();

    watchers.assertClean();
  });

  test("10. Jobs & Stream Terminal Filters, Tabs, Auto-scroll & Lock Credentials", async ({
    page,
  }) => {
    const watchers = attachRuntimeWatchers(page);
    await openConsole(page);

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
    await expect(page.getByTestId("btn-lock-session")).toHaveCount(0);

    watchers.assertClean();
  });

  test("11. Full Web UI Input/Output Matrix: Knowledge, Tracks & LiveDangerModal Boundaries", async ({
    page,
  }) => {
    const watchers = attachRuntimeWatchers(page);
    await openConsole(page);

    // 11a. KnowledgePage client-side validation + boundary search inputs
    await page.getByTestId("nav-knowledge").click();
    await expect(page.getByTestId("page-knowledge")).toBeVisible();

    const cutoffInput = page.getByTestId("ingest-cutoff-input");
    const origCutoff = await cutoffInput.inputValue();
    await cutoffInput.fill("not-a-date");
    await expect(page.getByTestId("ingest-validation-error")).toBeVisible();
    await expect(page.getByTestId("btn-knowledge-ingest")).toBeDisabled();
    await cutoffInput.fill(origCutoff || "2025-12-31");
    await expect(page.getByTestId("ingest-validation-error")).toHaveCount(0);

    const seedDirInput = page.getByTestId("ingest-seed-dir-input");
    await seedDirInput.fill("../etc");
    await expect(page.getByTestId("ingest-validation-error")).toBeVisible();
    await expect(page.getByTestId("btn-knowledge-ingest")).toBeDisabled();
    await seedDirInput.fill("seed_lineages");
    await expect(page.getByTestId("btn-knowledge-ingest")).toBeEnabled();

    // Mock delay clamping (9999 -> 2000)
    await page.getByTestId("ingest-mock-delay").fill("9999");
    await expect(page.getByTestId("ingest-mock-delay")).toHaveValue("2000");
    await page.getByTestId("ingest-mock-delay").fill("0");

    // Boundary searches: Unicode + FTS5 operator syntax + failure slice tag
    const ftsResp = page.waitForResponse(
      (r) => r.url().includes("/api/v1/knowledge/search") && r.status() === 200
    );
    await page.getByTestId("knowledge-search-input").fill("OR AND NOT ((()))");
    await page.getByTestId("btn-knowledge-search").click();
    expect((await ftsResp).status()).toBe(200);

    const tagResp = page.waitForResponse(
      (r) => r.url().includes("/api/v1/knowledge/search") && r.url().includes("q=quantization") && r.status() === 200
    );
    await page.getByTestId("knowledge-tag-quantization").click();
    expect((await tagResp).status()).toBe(200);
    await expect(page.getByTestId("knowledge-search-input")).toHaveValue("quantization");

    // 11b. TracksStudioPage input clamping, island validation & LiveDangerModal boundaries
    await page.getByTestId("nav-tracks").click();
    await expect(page.getByTestId("page-tracks")).toBeVisible();

    await page.getByTestId("track-rounds-input").fill("99");
    await expect(page.getByTestId("track-rounds-input")).toHaveValue("20");
    await page.getByTestId("track-rounds-input").fill("1");

    await page.getByTestId("track-mock-delay").fill("5000");
    await expect(page.getByTestId("track-mock-delay")).toHaveValue("2000");
    await page.getByTestId("track-mock-delay").fill("10");

    // Invalid island_id disables evolution run and shows alert
    const islandInput = page.getByTestId("track-island-input");
    await islandInput.fill("../evil island");
    await expect(page.getByTestId("track-island-error")).toBeVisible();
    await expect(page.getByTestId("btn-run-evolution")).toBeDisabled();

    // Valid island_id restores button and submits real 202 run
    await islandInput.fill("island_ps3_check");
    await expect(page.getByTestId("track-island-error")).toHaveCount(0);
    await expect(page.getByTestId("btn-run-evolution")).toBeEnabled();

    const runRespPromise = page.waitForResponse(
      (r) => r.url().includes("/api/v1/tracks/track_a/run") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-run-evolution").click();
    const runResp = await runRespPromise;
    expect(runResp.status()).toBe(202);
    const runJson = (await runResp.json()) as { data?: { job_id?: string } };
    expect(runJson.data?.job_id).toBeTruthy();

    // LiveDangerModal boundary checks (0 budget & lowercase phrase stay disabled; Escape closes)
    await page.getByTestId("mode-switch-live").click();
    await expect(page.getByTestId("live-danger-modal")).toBeVisible();
    await page.getByTestId("live-budget-input").fill("0");
    await page.getByTestId("live-confirm-text-input").fill("CONFIRM LIVE");
    await expect(page.getByTestId("live-confirm-submit")).toBeDisabled();

    await page.getByTestId("live-budget-input").fill("0.5");
    await page.getByTestId("live-confirm-text-input").fill("confirm live");
    await expect(page.getByTestId("live-confirm-submit")).toBeDisabled();

    await page.keyboard.press("Escape");
    await expect(page.getByTestId("live-danger-modal")).toHaveCount(0);

    watchers.assertClean();
  });

  test("12. Full Web UI Input/Output Matrix: Pareto Filter Reset, Meta Ref Validation & Jobs Transport", async ({
    page,
  }) => {
    const watchers = attachRuntimeWatchers(page);
    await openConsole(page);

    // 12a. ParetoLedgerPage track-scoped benchmark dropdown & auto-reset
    await page.getByTestId("nav-pareto").click();
    await expect(page.getByTestId("page-pareto")).toBeVisible();

    await page.getByTestId("filter-track").selectOption("track_b");
    await page.getByTestId("filter-benchmark").selectOption("ood_bench_vision");
    await expect(page.getByTestId("filter-benchmark")).toHaveValue("ood_bench_vision");

    // Switching to track_a clears incompatible track_b benchmark and hides it from options
    await page.getByTestId("filter-track").selectOption("track_a");
    await expect(page.getByTestId("filter-benchmark")).toHaveValue("");
    const benchOpts = await page.getByTestId("filter-benchmark").locator("option").allTextContents();
    expect(benchOpts).not.toContain("ood_bench_vision");

    // Exercise ab-arm filter & valid-only checkbox
    await page.getByTestId("filter-ab-arm").selectOption("none");
    await page.getByTestId("filter-valid-only").check();
    await page.getByTestId("filter-valid-only").uncheck();
    await page.getByTestId("filter-ab-arm").selectOption("");
    await page.getByTestId("filter-track").selectOption("");

    // Exercise all 4 ledger tabs
    for (const tab of ["baselines", "costs", "markdown", "experiments"] as const) {
      await page.getByTestId(`ledger-tab-${tab}`).click();
    }

    // 12b. MetaHarnessPage unsafe custom ref -> 400 error banner + recovery to active
    await page.getByTestId("nav-meta").click();
    await expect(page.getByTestId("page-meta")).toBeVisible();
    await expect(page.getByTestId("btn-load-harness-ref")).toBeDisabled();

    const badRefResp = page.waitForResponse(
      (r) => r.url().includes("/api/v1/meta/harness/") && r.status() === 400
    );
    await page.getByTestId("harness-custom-ref-input").fill("../../etc/passwd");
    await expect(page.getByTestId("btn-load-harness-ref")).toBeEnabled();
    await page.getByTestId("btn-load-harness-ref").click();
    expect((await badRefResp).status()).toBe(400);
    await expect(page.getByTestId("error-banner")).toBeVisible();

    const recoverResp = page.waitForResponse(
      (r) => r.url().includes("/api/v1/meta/harness/") && r.status() === 200
    );
    await page.getByTestId("harness-ref-select").selectOption("active");
    expect((await recoverResp).status()).toBe(200);

    // 12c. JobsStreamPage stream_ticket transport switch + non-matching log filter
    await page.getByTestId("nav-jobs").click();
    await expect(page.getByTestId("page-jobs")).toBeVisible();
    await page.getByTestId("jobs-filter-succeeded").click();
    const firstJob = page.locator('[data-testid^="job-queue-item-"]').first();
    await expect(firstJob).toBeVisible();
    await firstJob.click();

    await page.getByTestId("job-transport-select").selectOption("stream_ticket");
    const ticketResp = page.waitForResponse(
      (r) => r.url().includes("/stream-ticket") && r.status() === 200
    );
    await page.getByTestId("btn-job-reconnect").click();
    expect((await ticketResp).status()).toBe(200);

    await page.getByTestId("job-log-filter-input").fill("__no_such_frame_xyz__");
    await expect(page.getByTestId("job-terminal-output")).toContainText("No frames captured");
    await page.getByTestId("job-log-filter-input").fill("");

    watchers.assertClean();
  });

  test("13. Comprehensive Controls: Overview Jumps, Track B 2-Layer, External CRUD, LIVE Controls & SSE Drawer", async ({
    page,
  }) => {
    const watchers = attachRuntimeWatchers(page);
    await openConsole(page);

    // Overview topbar & readiness badges + navigation jumps
    await expect(page.getByTestId("topbar-cost-progress")).toBeVisible();
    await expect(page.getByTestId("overview-cli-readiness")).toBeVisible();
    await expect(page.getByTestId("topbar-cli-status")).toBeVisible();

    await page.getByTestId("overview-view-all-jobs").click();
    await expect(page.getByTestId("page-jobs")).toBeVisible();

    await page.getByTestId("nav-overview").click();
    const inspectJobBtn = page.locator('[data-testid^="overview-stream-job-"]').first();
    await expect(inspectJobBtn).toBeVisible();
    await inspectJobBtn.click();
    await expect(page.getByTestId("page-jobs")).toBeVisible();

    // Tracks Studio: Track B (2 pure-training layers, zero prompt layer)
    await page.getByTestId("nav-tracks").click();
    await expect(page.getByTestId("page-tracks")).toBeVisible();
    await page.getByTestId("track-switch-track_b").click();
    await expect(page.getByTestId("track-axis-matrix")).toContainText("data_and_training");
    await expect(page.getByTestId("track-axis-matrix")).toContainText("model_arch_loss_optim");
    await expect(page.getByTestId("track-axis-matrix").locator("tbody tr")).toHaveCount(2);

    // Inspect both Track B axis files & close with Escape
    await page.getByTestId("btn-inspect-axis-file-0-0").click();
    await expect(page.getByTestId("axis-file-inspector")).toContainText("EVOLVE-BLOCK");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("axis-file-inspector")).toBeHidden();

    await page.getByTestId("btn-inspect-axis-file-1-0").click();
    await expect(page.getByTestId("axis-file-inspector")).toContainText("EVOLVE-BLOCK");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("axis-file-inspector")).toBeHidden();

    // Run Track B baseline + 1-round evolution -> verify generational comparison panel
    await page.getByTestId("track-benchmark-select").selectOption("ci_mock_b");
    const baseBPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/tracks/track_b/baseline") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-run-baseline").click();
    expect((await baseBPromise).status()).toBe(202);
    await expect(page.getByTestId("sse-drawer")).toContainText("succeeded");

    await page.getByTestId("track-rounds-input").fill("1");
    await page.getByTestId("track-mock-delay").fill("0");
    const runBPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/tracks/track_b/run") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-run-evolution").click();
    expect((await runBPromise).status()).toBe(202);
    await expect(page.getByTestId("sse-drawer")).toContainText("succeeded");
    await expect(page.getByTestId("tracks-generational-comparison")).toBeVisible();

    // Built-in Track B external repo validate & run
    await page.getByTestId("btn-validate-ext-detr_official_vision").click();
    await expect(page.getByTestId("external-repo-validation-msg")).toContainText(
      "detr_official_vision"
    );
    const extBRunPromise = page.waitForResponse(
      (r) =>
        r.url().endsWith("/api/v1/external-repos/detr_official_vision/run") &&
        r.request().method() === "POST"
    );
    await page.getByTestId("btn-run-ext-detr_official_vision").click();
    expect((await extBRunPromise).status()).toBe(202);
    await expect(page.getByTestId("sse-drawer")).toContainText("succeeded");

    // External Repo full Create -> Edit -> Validate -> Save -> Delete flow
    await page.getByTestId("btn-open-external-modal").click();
    await expect(page.getByTestId("external-repo-modal")).toBeVisible();
    await page.getByTestId("ext-repo-id-input").fill("e2e_full_crud_repo");
    await page.getByTestId("ext-display-name-input").fill("E2E Full CRUD Repo");
    await page.getByTestId("ext-model-family-input").fill("detr");
    await page.getByTestId("ext-git-ref-input").fill("main");
    await page.getByTestId("ext-license-select").selectOption("MIT");
    await page.getByTestId("ext-github-url-input").fill("https://github.com/example/detr-demo");
    await page.getByTestId("ext-local-path-input").fill("workspace/mounted_repos/e2e_full_crud");
    await page
      .getByTestId("ext-entrypoint-input")
      .fill("python train.py --metrics-out {metrics_path}");
    await page.getByTestId("ext-metrics-path-input").fill("metrics.json");
    await page.getByTestId("ext-primary-key-input").fill("mAP");
    await page.getByTestId("btn-modal-validate-ext").click();
    await expect(page.getByTestId("ext-modal-validation-msg")).toContainText("e2e_full_crud_repo");
    await page.getByTestId("btn-submit-ext-repo").click();
    await expect(page.getByTestId("external-repo-card-e2e_full_crud_repo")).toContainText(
      "E2E Full CRUD Repo"
    );

    // Edit existing custom repo (repo_id locked)
    await page.getByTestId("btn-edit-ext-e2e_full_crud_repo").click();
    await expect(page.getByTestId("external-repo-modal")).toBeVisible();
    await expect(page.getByTestId("ext-repo-id-input")).toBeDisabled();
    await page.getByTestId("ext-display-name-input").fill("E2E Updated CRUD Repo");
    await page.getByTestId("btn-submit-ext-repo").click();
    await expect(page.getByTestId("external-repo-card-e2e_full_crud_repo")).toContainText(
      "E2E Updated CRUD Repo"
    );
    await page.getByTestId("btn-delete-ext-e2e_full_crud_repo").click();
    await expect(page.getByTestId("external-repo-card-e2e_full_crud_repo")).toBeHidden();

    // LIVE Danger Modal X / Cancel + Provider/CLI/Model controls
    await page.getByTestId("mode-switch-live").click();
    await expect(page.getByTestId("live-danger-modal")).toBeVisible();
    await page.getByTestId("live-danger-close").click();
    await expect(page.getByTestId("live-danger-modal")).toBeHidden();

    await page.getByTestId("mode-switch-live").click();
    await expect(page.getByTestId("live-danger-modal")).toBeVisible();
    await page.getByTestId("live-confirm-cancel").click();
    await expect(page.getByTestId("live-danger-modal")).toBeHidden();

    await page.getByTestId("mode-switch-live").click();
    await page.getByTestId("live-budget-input").fill("0.5");
    await page.getByTestId("live-confirm-text-input").fill("CONFIRM LIVE");
    await page.getByTestId("live-confirm-submit").click();
    await expect(page.getByTestId("track-provider-select")).toBeVisible();

    await page.getByTestId("track-provider-select").selectOption("anthropic");
    await expect(page.getByTestId("track-model-select")).toBeVisible();
    await page.getByTestId("track-provider-select").selectOption("openai");
    await page.getByTestId("track-provider-select").selectOption("local_cli");
    await page.getByTestId("track-cli-agent").selectOption("claude");
    await page.getByTestId("track-cli-agent").selectOption("agy");
    await page.getByTestId("track-model-select").selectOption("");
    await page.getByTestId("mode-switch-mock").click();

    // SSE Drawer collapse/expand, reconnect & open jobs page
    await page.getByTestId("sse-drawer-toggle").click();
    await expect(page.getByTestId("sse-drawer")).toHaveCSS("height", "36px");
    await page.getByTestId("sse-drawer-toggle").click();
    await expect(page.getByTestId("sse-drawer")).toHaveCSS("height", "280px");
    await page.getByTestId("sse-drawer-reconnect").click();
    await page.getByTestId("sse-drawer-open-jobs").click();
    await expect(page.getByTestId("page-jobs")).toBeVisible();

    watchers.assertClean();
  });

  test("14. Comprehensive Controls: Downloads, Knowledge Filters & Fail-Closed, Meta Files, Jobs Cancel", async ({
    page,
  }) => {
    const watchers = attachRuntimeWatchers(page);
    await openConsole(page);

    // KnowledgePage: track filter + remaining failure-slice tag pills + fail-closed ingest
    await page.getByTestId("nav-knowledge").click();
    await expect(page.getByTestId("page-knowledge")).toBeVisible();
    for (const tid of ["track_a", "track_b", ""] as const) {
      await page.getByTestId("knowledge-track-filter").selectOption(tid);
    }
    for (const tag of ["oom", "latency", "augmentation", "calibration"] as const) {
      const tagReq = page.waitForResponse(
        (r) =>
          r.url().includes("/api/v1/knowledge/search") &&
          r.url().includes(`q=${tag}`) &&
          r.status() === 200
      );
      await page.getByTestId(`knowledge-tag-${tag}`).click();
      expect((await tagReq).status()).toBe(200);
    }
    await page.getByTestId("checkbox-drop-post-cutoff").uncheck();
    const failIngestResp = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/knowledge/ingest") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-knowledge-ingest").click();
    expect((await failIngestResp).status()).toBe(202);
    await expect(page.getByTestId("ingest-quarantine-banner")).toContainText("failed");
    await page.getByTestId("checkbox-drop-post-cutoff").check();

    // ParetoLedgerPage: all tabs + Pareto Markdown download + Escape close on detail drawer
    await page.getByTestId("nav-pareto").click();
    await expect(page.getByTestId("page-pareto")).toBeVisible();
    await page.getByTestId("ledger-tab-baselines").click();
    await page.getByTestId("ledger-tab-costs").click();
    await page.getByTestId("ledger-tab-markdown").click();
    await expect(page.getByTestId("pareto-markdown-view")).toContainText(
      "# Pareto Frontier Dashboard"
    );

    const [mdDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.getByTestId("btn-download-pareto-md").click(),
    ]);
    expect(mdDownload.suggestedFilename()).toBe("pareto_dashboard.md");

    await page.getByTestId("ledger-tab-experiments").click();
    const firstExpRow = page.locator('[data-testid^="exp-row-"]').first();
    await expect(firstExpRow).toBeVisible();
    await firstExpRow.click();
    await expect(page.getByTestId("experiment-detail-drawer")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("experiment-detail-drawer")).toBeHidden();

    // Outer Coordinator (MetaHarnessPage): inspect multiple harness files
    await page.getByTestId("nav-meta").click();
    await expect(page.getByTestId("page-meta")).toBeVisible();
    const harnessFiles = page.locator('[data-testid^="harness-file-"]');
    await expect(harnessFiles.first()).toBeVisible();
    const count = await harnessFiles.count();
    if (count >= 2) {
      await harnessFiles.nth(1).click();
      await expect(page.getByTestId("harness-code-viewer")).not.toBeEmpty();
    }

    // JobsStreamPage: generational panel + JSON download on succeeded track_run job
    await page.getByTestId("nav-jobs").click();
    await expect(page.getByTestId("page-jobs")).toBeVisible();
    await page.getByTestId("jobs-filter-succeeded").click();
    const trackRunItem = page
      .locator('[data-testid^="job-queue-item-"]')
      .filter({ hasText: "track_run" })
      .first();
    await expect(trackRunItem).toBeVisible();
    await trackRunItem.click();
    await page.getByTestId("job-tab-result").click();
    await expect(page.getByTestId("job-generational-comparison")).toBeVisible();
    await expect(page.getByTestId("generational-comparison-table")).toBeVisible();

    const [jsonDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.getByTestId("btn-download-job-json").click(),
    ]);
    expect(jsonDownload.suggestedFilename()).toMatch(/^rsi_job_.*\.json$/);

    // 409 Jump to Job + Cancel directly inside JobsStreamPage
    await page.getByTestId("nav-tracks").click();
    await page.getByTestId("track-switch-track_a").click();
    await page.getByTestId("track-benchmark-select").selectOption("ci_mock_a");
    await page.getByTestId("track-rounds-input").fill("4");
    await page.getByTestId("track-mock-delay").fill("1000");
    const longRunPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/tracks/track_a/run") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-run-evolution").click();
    expect((await longRunPromise).status()).toBe(202);
    await expect(page.getByTestId("lock-pill-track_a")).toContainText("LOCKED");

    const conflictRespPromise = page.waitForResponse(
      (r) => r.url().endsWith("/api/v1/tracks/track_a/run") && r.request().method() === "POST"
    );
    await page.getByTestId("btn-run-evolution").click();
    expect((await conflictRespPromise).status()).toBe(409);
    await expect(page.getByTestId("conflict-lock-banner")).toBeVisible();
    await page.getByTestId("btn-jump-active-job").click();
    await expect(page.getByTestId("page-jobs")).toBeVisible();

    const cancelRespPromise = page.waitForResponse(
      (r) => r.url().includes("/cancel") && r.request().method() === "POST"
    );
    await expect(page.getByTestId("btn-job-cancel")).toBeEnabled();
    await page.getByTestId("btn-job-cancel").click();
    expect((await cancelRespPromise).status()).toBe(200);
    await expect(page.getByTestId("lock-pill-track_a")).not.toContainText("LOCKED");

    watchers.assertClean();
  });
});
