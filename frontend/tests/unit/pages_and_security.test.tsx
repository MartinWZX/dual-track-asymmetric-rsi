import fs from "node:fs";
import path from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RsiApiClientError, type RsiApiClient } from "../../src/api/client";
import { App, AppErrorBoundary } from "../../src/App";
import { splitCommandArgs } from "../../src/pages/TracksStudioPage";

vi.mock("echarts", () => ({
  init: vi.fn(() => ({
    on: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
    setOption: vi.fn(),
  })),
}));

function buildPopulatedClient(overrides: Partial<RsiApiClient> = {}): RsiApiClient {
  const trackDetailA = {
    spec: {
      track_id: "track_a" as const,
      track_dir: "tracks/track_a_llm",
      runner_module: "tracks.track_a_llm.runner",
      harness_dir: "harnesses/track_a_llm",
      judge_module: "eval_readonly.judges.track_a_judge",
      baseline_runner_module: "eval_readonly.baselines.llm_baseline_runner",
      schedule_path: "configs/schedule_track_a.yaml",
    },
    schedule: {
      track_id: "track_a" as const,
      max_cycles_per_axis: 1,
      axes: [
        {
          axis_id: "prompt_axis",
          mutable_files: ["tracks/track_a_llm/local_prompt.md"],
          description: "Prompt template evolution",
        },
      ],
    },
    benchmarks: [
      {
        benchmark_id: "ci_mock_a",
        track_id: "track_a" as const,
        tier: "ci_mock" as const,
        inputs_path: "eval_readonly/datasets/ci_mock_inputs.jsonl",
        truth_path: "eval_readonly/datasets/ci_mock_truth.jsonl",
        max_vram_mb: 4096,
        min_fps: 5,
        description: "Mock LLM bench",
      },
    ],
    fsm_state: {
      track_id: "track_a" as const,
      status: "IDLE" as const,
      active_harness_commit: "h-commit-1",
      pending_revision_id: null,
      ab_benchmark_id: null,
      base_harness_commit: null,
      cand_harness_commit: null,
      anchor_code_commit: null,
      anchor_frontier: 0.72,
      consecutive_rollbacks: 0,
      cooldown_remaining: 0,
      benchmark_axis_cursors: { ci_mock_a: 0 },
    },
  };

  return {
    getHealth: vi.fn().mockResolvedValue({
      status: "ok",
      version: "0.1.0",
      runtime_profile: "ci_mock",
      sandbox_mode: "subprocess_pgroup",
      auth_enabled: true,
      docs_enabled: false,
      timestamp_utc: "2026-01-01T00:00:00Z",
    }),
    getConfig: vi.fn().mockResolvedValue({
      runtime_profile: "ci_mock",
      sandbox_mode: "subprocess_pgroup",
      knowledge_cutoff_date: "2026-01-01",
      daily_budget_usd: 10,
      run_budget_usd: 2,
      max_cli_calls_per_run: 60,
      min_trials: 2,
      max_consecutive_rollbacks: 3,
      cooldown_cycles: 2,
      slope_epsilon: 0.005,
      min_valid_rate_floor: 0.6,
      eval_seeds: [42, 1337],
      fixed_val_subset: true,
      eval_manifest_path: "eval_readonly/integrity_manifest.sha256",
      eval_manifest_anchor_sha256: "a".repeat(64),
      tracks: { track_a: trackDetailA.spec },
      benchmarks: { ci_mock_a: trackDetailA.benchmarks[0] },
      available_models: {
        "gpt-4o-mini": {
          provider: "openai",
          billing_mode: "metered_api",
          input_usd_per_1m_tokens: 0.15,
          cache_read_usd_per_1m_tokens: 0.075,
          cache_write_usd_per_1m_tokens: 0,
          output_usd_per_1m_tokens: 0.6,
        },
      },
      local_cli_agents: ["agy"],
      outer_coordinator_frozen: false,
    }),
    getEnvStatus: vi.fn().mockResolvedValue({
      provider: "mock",
      local_cli_agent: "agy",
      openai_api_key_configured: false,
      anthropic_api_key_configured: false,
      api_base_url_configured: false,
      api_token_configured: true,
      sandbox_mode: "subprocess_pgroup",
      runtime_profile: "ci_mock",
    }),
    verifyManifest: vi.fn().mockResolvedValue({
      verified: true,
      manifest_path: "eval_readonly/integrity_manifest.sha256",
      anchor_sha256: "a".repeat(64),
      error_message: null,
    }),
    getTracks: vi.fn().mockResolvedValue({ tracks: [trackDetailA] }),
    getTrackDetail: vi.fn().mockResolvedValue(trackDetailA),
    getTrackAxisFile: vi.fn().mockResolvedValue({
      track_id: "track_a",
      axis_id: "prompt_axis",
      file_path: "tracks/track_a_llm/local_prompt.md",
      source_ref: "baseline",
      content: "<!-- EVOLVE-BLOCK-START -->\n<script>alert(1)</script>\n<!-- EVOLVE-BLOCK-END -->",
      evolve_block_content: "<script>alert(1)</script>\n",
      evolve_start_line: 1,
      evolve_end_line: 3,
    }),
    runTrackBaseline: vi.fn().mockResolvedValue({
      job_id: "job-base-1",
      kind: "track_baseline",
      status: "queued",
      track_id: "track_a",
      benchmark_id: "ci_mock_a",
      created_utc: "2026-01-01T00:00:00Z",
    }),
    runTrackEvolution: vi.fn(),
    listExperiments: vi.fn().mockResolvedValue({
      items: [
        {
          experiment_id: 101,
          track_id: "track_a",
          benchmark_id: "ci_mock_a",
          island_id: "island-0",
          axis_id: "prompt_axis",
          code_commit_hash: "code111",
          harness_commit_hash: "h-commit-1",
          eval_manifest_sha256: "b".repeat(64),
          config_sha256: "c".repeat(64),
          primary_score: 0.85,
          effective_fps: 12.5,
          peak_vram_mb: 512,
          vram_scope: "cpu_mock_zero",
          valid: true,
          ab_arm: "none",
          meta_revision_id: null,
          created_utc: "2026-01-01T00:00:00Z",
        },
      ],
      total: 1,
      limit: 25,
      offset: 0,
    }),
    getExperimentDetail: vi.fn().mockResolvedValue({
      experiment_id: 101,
      track_id: "track_a",
      benchmark_id: "ci_mock_a",
      island_id: "island-0",
      axis_id: "prompt_axis",
      code_commit_hash: "code111",
      harness_commit_hash: "h-commit-1",
      eval_manifest_sha256: "b".repeat(64),
      config_sha256: "c".repeat(64),
      primary_score: 0.85,
      effective_fps: 12.5,
      peak_vram_mb: 512,
      vram_scope: "cpu_mock_zero",
      valid: true,
      veto_reasons: [],
      error_buckets: { reasoning_count: 1 },
      applied_constraints_sha256: "d".repeat(64),
      ab_arm: "none",
      meta_revision_id: null,
      created_utc: "2026-01-01T00:00:00Z",
      is_frontier: true,
    }),
    listBaselines: vi.fn().mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 }),
    listMetaRevisions: vi.fn().mockResolvedValue({
      items: [
        {
          revision_id: 1,
          track_id: "track_a",
          benchmark_id: "ci_mock_a",
          decision: "ACCEPT_MERGE",
          k_base: 0.02,
          k_cand: 0.04,
          delta_k: 0.02,
          r_valid: 1.0,
          common_prefix_n: 3,
          new_status: "IDLE",
          new_active_harness_commit: "h-commit-2",
          best_frontier_commit: "code111",
          consecutive_rollbacks: 0,
          cooldown_remaining: 0,
          created_utc: "2026-01-01T00:00:00Z",
        },
      ],
      total: 1,
      limit: 50,
      offset: 0,
    }),
    getParetoDashboard: vi.fn().mockResolvedValue({
      groups: [],
      markdown: "# Pareto Frontier",
    }),
    getCostSummary: vi.fn().mockResolvedValue({
      total_cost_usd: 0.05,
      today_utc: "2026-01-01",
      today_cost_usd: 0.05,
      daily_budget_usd: 10,
      entries: [],
      total: 0,
      limit: 50,
      offset: 0,
    }),
    getMetaState: vi.fn().mockResolvedValue({
      states: {
        track_a: {
          track_id: "track_a",
          status: "COOLDOWN",
          active_harness_commit: "h-commit-1",
          pending_revision_id: null,
          ab_benchmark_id: null,
          base_harness_commit: null,
          cand_harness_commit: null,
          anchor_code_commit: null,
          anchor_frontier: 0.72,
          consecutive_rollbacks: 1,
          cooldown_remaining: 2,
          benchmark_axis_cursors: {},
        },
        track_b: {
          track_id: "track_b",
          status: "PENDING_AB_EVAL",
          active_harness_commit: "h-commit-b1",
          pending_revision_id: 2,
          ab_benchmark_id: "ci_mock_b",
          base_harness_commit: "h-commit-b1",
          cand_harness_commit: "h-commit-b2",
          anchor_code_commit: "code-b1",
          anchor_frontier: 0.61,
          consecutive_rollbacks: 0,
          cooldown_remaining: 0,
          benchmark_axis_cursors: {},
        },
      },
      outer_coordinator_frozen: false,
    }),
    getMetaHarness: vi.fn().mockResolvedValue({
      track_id: "track_a",
      ref: "active",
      files: { "system_prompt.md": "Line 1\nLine 2" },
    }),
    proposeMetaRevision: vi.fn(),
    evaluateMetaRevision: vi.fn(),
    getKnowledgeStats: vi.fn().mockResolvedValue({
      db_exists: true,
      total_triplets: 3,
      triplets_by_track: { track_a: 2, track_b: 1 },
      latest_published_date: "2025-11-01",
    }),
    searchKnowledge: vi.fn().mockResolvedValue({
      query: "reasoning",
      track_id: null,
      triplets: [],
      total: 0,
      limit: 50,
      offset: 0,
    }),
    ingestKnowledge: vi.fn().mockResolvedValue({
      job_id: "job-ingest-1",
      kind: "knowledge_ingest",
      status: "queued",
      track_id: null,
      benchmark_id: null,
      created_utc: "2026-01-01T00:00:00Z",
    }),
    listJobs: vi.fn().mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 }),
    getJob: vi.fn().mockResolvedValue({
      job_id: "job-ingest-1",
      kind: "knowledge_ingest",
      status: "succeeded",
      track_id: null,
      benchmark_id: null,
      request_payload: { drop_post_cutoff: true },
      result_payload: {
        ingested_nodes: 4,
        ingested_triplets: 3,
        quarantined_post_cutoff_count: 2,
        cutoff_date: "2026-01-01",
      },
      error: null,
      progress: 1,
      progress_message: "Done",
      cancel_requested: false,
      created_utc: "2026-01-01T00:00:00Z",
      started_utc: "2026-01-01T00:00:01Z",
      finished_utc: "2026-01-01T00:00:02Z",
    }),
    cancelJob: vi.fn(),
    createStreamTicket: vi.fn(),
    listExternalRepos: vi.fn().mockResolvedValue({ repos: [] }),
    validateExternalRepo: vi.fn(),
    registerExternalRepo: vi.fn(),
    deleteExternalRepo: vi.fn().mockResolvedValue({
      repo_id: "custom_repo",
      deleted: true,
      restored_builtin: false,
    }),
    analyzeExternalRepo: vi.fn(),
    codifyExternalRepo: vi.fn(),
    runExternalRepo: vi.fn(),
    exportTrackModel: vi.fn().mockResolvedValue({
      track_id: "track_a",
      benchmark_id: "ci_mock_a",
      commit_hash: "abcdef123456",
      export_format: "native",
      export_dir: "exports/track_a/ci_mock_a/abcdef123456",
      exported_files: ["tracks/track_a_llm/local_prompt.md"],
      manifest_sha256: "a".repeat(64),
      primary_score: 0.85,
      notes: "ok",
    }),
    exportExternalRepo: vi.fn().mockResolvedValue({
      repo_id: "custom_repo",
      track_id: "track_a",
      commit_hash: "abcdef123456",
      export_format: "native",
      export_dir: "exports/custom_repo/exported_model",
      exported_files: ["recipes/train.py"],
      manifest_sha256: "b".repeat(64),
      mock: true,
      notes: "ok",
    }),
    runExternalRepoHoldout: vi.fn(),
    ...overrides,
  };
}

describe("M25/M26 Domain Pages & Security Compliance", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("enforces LIVE confirmation modal, surfaces 409 lock banner, and supports theme toggle", async () => {
    const user = userEvent.setup();
    const runTrackEvolution = vi.fn().mockRejectedValue(
      new RsiApiClientError({
        status: 409,
        code: "JOB_CONFLICT",
        message: "Active job already holds lock",
        requestId: "req-409",
        details: { active_job_id: "job-active-77", lock_key: "track:track_a:ci_mock_a" },
      })
    );
    const client = buildPopulatedClient({ runTrackEvolution });

    render(<App initialClientFactory={() => client} />);
    await waitFor(() => expect(screen.getByTestId("page-overview")).toBeInTheDocument());

    // Theme toggle switches light <-> dark
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    await user.click(screen.getByTestId("btn-theme-toggle"));
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");

    // Navigate to Tracks Studio
    await user.click(screen.getByTestId("nav-tracks"));
    expect(await screen.findByTestId("page-tracks")).toBeInTheDocument();

    // Switching MOCK -> LIVE opens red confirmation modal requiring CONFIRM LIVE + budget > 0
    await user.click(screen.getByTestId("mode-switch-live"));
    expect(await screen.findByTestId("live-danger-modal")).toBeInTheDocument();
    const confirmBtn = screen.getByTestId("live-confirm-submit");
    expect(confirmBtn).toBeDisabled();

    await user.type(screen.getByTestId("live-confirm-text-input"), "CONFIRM LIVE");
    expect(confirmBtn).toBeEnabled();
    await user.click(confirmBtn);

    // Submitting Run Evolution hits 409 -> renders conflict-lock-banner with Jump button
    await user.click(screen.getByTestId("btn-run-evolution"));
    expect(await screen.findByTestId("conflict-lock-banner")).toBeInTheDocument();
    expect(screen.getByTestId("btn-jump-active-job")).toBeInTheDocument();
  });

  it("opens Experiment Detail Drawer on Pareto row click, closes with Esc, and enforces Meta FSM gating", async () => {
    const user = userEvent.setup();
    const client = buildPopulatedClient();

    render(<App initialClientFactory={() => client} />);
    await waitFor(() => expect(screen.getByTestId("page-overview")).toBeInTheDocument());

    // Pareto & Ledger drawer + Esc close
    await user.click(screen.getByTestId("nav-pareto"));
    await user.click(await screen.findByTestId("exp-row-101"));
    expect(await screen.findByTestId("experiment-detail-drawer")).toBeInTheDocument();
    expect(await screen.findByText("reasoning_count")).toBeInTheDocument();

    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByTestId("experiment-detail-drawer")).not.toBeInTheDocument();
    });

    // Meta & Harness FSM gating: track_a is COOLDOWN -> Propose and Evaluate disabled
    await user.click(screen.getByTestId("nav-meta"));
    expect(await screen.findByTestId("page-meta")).toBeInTheDocument();
    expect(screen.getByTestId("btn-open-propose")).toBeDisabled();
    expect(screen.getByTestId("btn-meta-evaluate")).toBeDisabled();

    // Switch to track_b (PENDING_AB_EVAL) -> Evaluate enabled, Propose disabled
    await user.click(screen.getByTestId("meta-track-track_b"));
    expect(screen.getByTestId("btn-open-propose")).toBeDisabled();
    expect(screen.getByTestId("btn-meta-evaluate")).toBeEnabled();

    // Knowledge ingest binds quarantined_post_cutoff_count from completed job result
    await user.click(screen.getByTestId("nav-knowledge"));
    await user.click(await screen.findByTestId("btn-knowledge-ingest"));
    expect(await screen.findByTestId("ingest-quarantine-banner")).toHaveTextContent(
      "quarantined_post_cutoff_count=2"
    );
  });

  it("contains zero forbidden security patterns or external CDN links across frontend sources", () => {
    const frontendRoot = path.resolve(__dirname, "../..");
    const filesToScan = [path.join(frontendRoot, "index.html")];

    function walkSrc(dir: string): void {
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) {
          if (entry.name !== "generated") {
            walkSrc(full);
          }
        } else if (/\.(ts|tsx|css|html)$/.test(entry.name)) {
          filesToScan.push(full);
        }
      }
    }
    walkSrc(path.join(frontendRoot, "src"));

    const forbidden = [
      "dangerouslySetInnerHTML",
      "eval(",
      "new Function",
      "window.alert",
      "window.confirm",
      "window.prompt",
      "localStorage",
      "fonts.googleapis.com",
      "unpkg.com",
      "jsdelivr.net",
      "http://127.0.0.1:",
      "http://localhost:",
    ];

    for (const filePath of filesToScan) {
      const content = fs.readFileSync(filePath, "utf-8");
      for (const pattern of forbidden) {
        expect(content, `Forbidden pattern ${pattern} found in ${filePath}`).not.toContain(pattern);
      }
    }
  });

  it("enforces client-side I/O validation on Tracks, Knowledge, Pareto filters, and Jobs cancel error (DEF-PS3-002..005)", async () => {
    const user = userEvent.setup();
    const client = buildPopulatedClient();
    const runningJob = {
      job_id: "job-active-1",
      kind: "track_run" as const,
      status: "running" as const,
      track_id: "track_a" as const,
      benchmark_id: "ci_mock_a",
      request_payload: {},
      result_payload: null,
      error: null,
      progress: 0.4,
      progress_message: "running",
      cancel_requested: false,
      created_utc: "2026-03-01T00:00:00Z",
      started_utc: "2026-03-01T00:00:01Z",
      finished_utc: null,
    };
    client.listJobs = vi.fn().mockResolvedValue({
      items: [runningJob],
      total: 1,
      limit: 100,
      offset: 0,
    });
    client.getJob = vi.fn().mockResolvedValue(runningJob);
    client.cancelJob = vi.fn(async () => {
      throw new Error("Simulated cancel rejection");
    });

    render(<App initialClientFactory={() => client} />);
    await waitFor(() => expect(screen.getByTestId("page-overview")).toBeInTheDocument());

    // DEF-PS3-002: TracksStudioPage invalid island_id blocks submission with inline error
    await user.click(screen.getByTestId("nav-tracks"));
    expect(await screen.findByTestId("page-tracks")).toBeInTheDocument();
    const islandInput = screen.getByTestId("track-island-input");
    await user.clear(islandInput);
    await user.type(islandInput, "../bad island");
    expect(await screen.findByTestId("track-island-error")).toBeInTheDocument();
    expect(screen.getByTestId("btn-run-evolution")).toBeDisabled();
    await user.clear(islandInput);
    await user.type(islandInput, "island_ok_1");
    expect(screen.queryByTestId("track-island-error")).not.toBeInTheDocument();
    expect(screen.getByTestId("btn-run-evolution")).toBeEnabled();

    // DEF-PS3-003: KnowledgePage invalid cutoff date and traversal seed_dir block ingest
    await user.click(screen.getByTestId("nav-knowledge"));
    expect(await screen.findByTestId("page-knowledge")).toBeInTheDocument();
    const cutoffInput = screen.getByTestId("ingest-cutoff-input");
    await user.clear(cutoffInput);
    await user.type(cutoffInput, "2025/99/99");
    expect(await screen.findByTestId("ingest-validation-error")).toBeInTheDocument();
    expect(screen.getByTestId("btn-knowledge-ingest")).toBeDisabled();
    await user.clear(cutoffInput);
    await user.type(cutoffInput, "2025-12-31");
    expect(screen.queryByTestId("ingest-validation-error")).not.toBeInTheDocument();

    const seedDirInput = screen.getByTestId("ingest-seed-dir-input");
    await user.clear(seedDirInput);
    await user.type(seedDirInput, "../etc");
    expect(await screen.findByTestId("ingest-validation-error")).toBeInTheDocument();
    expect(screen.getByTestId("btn-knowledge-ingest")).toBeDisabled();
    await user.clear(seedDirInput);
    await user.type(seedDirInput, "seed_lineages");
    expect(screen.getByTestId("btn-knowledge-ingest")).toBeEnabled();

    // DEF-PS3-004: ParetoLedgerPage track filter scopes benchmark dropdown & clears mismatch
    await user.click(screen.getByTestId("nav-pareto"));
    expect(await screen.findByTestId("page-pareto")).toBeInTheDocument();
    await user.selectOptions(screen.getByTestId("filter-track"), "track_a");
    await user.selectOptions(screen.getByTestId("filter-benchmark"), "ci_mock_a");
    expect((screen.getByTestId("filter-benchmark") as HTMLSelectElement).value).toBe("ci_mock_a");
    await user.selectOptions(screen.getByTestId("filter-track"), "track_b");
    expect((screen.getByTestId("filter-benchmark") as HTMLSelectElement).value).toBe("");

    // DEF-PS3-005: JobsStreamPage surfaces cancelMutation error in alert banner
    await user.click(screen.getByTestId("nav-jobs"));
    expect(await screen.findByTestId("page-jobs")).toBeInTheDocument();
    const runningItem = await screen.findByTestId("job-queue-item-job-active-1");
    await user.click(runningItem);
    const cancelBtn = screen.getByTestId("btn-job-cancel");
    await waitFor(() => expect(cancelBtn).toBeEnabled());
    await user.click(cancelBtn);
    expect(await screen.findByTestId("job-cancel-error")).toHaveTextContent(
      "Simulated cancel rejection"
    );
  });

  it("forwards user_prompt on evolution runs and triggers direct model export", async () => {
    const user = userEvent.setup();
    const runTrackEvolution = vi.fn().mockResolvedValue({
      job_id: "job-prompt-1",
      kind: "track_run",
      status: "queued",
      track_id: "track_a",
      benchmark_id: "ci_mock_a",
      created_utc: "2026-03-01T00:00:00Z",
    });
    const exportTrackModel = vi.fn().mockResolvedValue({
      track_id: "track_a",
      benchmark_id: "ci_mock_a",
      commit_hash: "1234567890ab",
      export_format: "native",
      export_dir: "exports/track_a/ci_mock_a/1234567890ab",
      exported_files: ["tracks/track_a_llm/local_prompt.md"],
      manifest_sha256: "c".repeat(64),
      primary_score: 0.91,
      notes: "Direct export",
    });
    const client = buildPopulatedClient({ runTrackEvolution, exportTrackModel });
    render(<App initialClientFactory={() => client} />);
    await waitFor(() => expect(screen.getByTestId("page-overview")).toBeInTheDocument());
    await user.click(screen.getByTestId("nav-tracks"));
    expect(await screen.findByTestId("page-tracks")).toBeInTheDocument();

    const promptBox = screen.getByTestId("track-user-prompt-input");
    await user.type(promptBox, "Reduce hallucination and keep VRAM low");
    await user.click(screen.getByTestId("btn-run-evolution"));
    await waitFor(() =>
      expect(runTrackEvolution).toHaveBeenCalledWith(
        "track_a",
        expect.objectContaining({
          user_prompt: "Reduce hallucination and keep VRAM low",
        })
      )
    );

    await user.click(screen.getByTestId("btn-export-track-model"));
    expect(await screen.findByTestId("export-result-banner")).toHaveTextContent(
      "exports/track_a/ci_mock_a/1234567890ab"
    );
    expect(exportTrackModel).toHaveBeenCalledWith("track_a", {
      benchmark_id: "ci_mock_a",
      export_format: "native",
    });
  });

  it("supports EN/ZH locale toggle, white-box axis file inspector (XSS-safe), and generational comparison panel", async () => {
    const user = userEvent.setup();
    const client = buildPopulatedClient({
      getEnvStatus: vi.fn().mockResolvedValue({
        provider: "local_cli",
        local_cli_agent: "agy",
        openai_api_key_configured: false,
        anthropic_api_key_configured: false,
        api_base_url_configured: false,
        api_token_configured: true,
        sandbox_mode: "subprocess_pgroup",
        runtime_profile: "ci_mock",
        local_cli_agent_available: { agy: true, claude: false },
        gpu_available: false,
        webui_bundled: true,
      }),
      listJobs: vi.fn().mockResolvedValue({
        items: [
          {
            job_id: "job-gen-1",
            kind: "track_run",
            status: "succeeded",
            track_id: "track_a",
            benchmark_id: "ci_mock_a",
            request_payload: { rounds: 2 },
            result_payload: {
              track_id: "track_a",
              benchmark_id: "ci_mock_a",
              island_id: "island-0",
              rounds: [
                {
                  round: 1,
                  experiment_id: 1,
                  valid: true,
                  primary_score: 0.78,
                  effective_fps: 12.1,
                  peak_vram_mb: 256,
                  code_commit_hash: "abc123456789",
                  axis_id: "local_prompt_harness",
                  baseline_score: 0.72,
                  score_delta: 0.06,
                  promoted: true,
                  rolled_back: false,
                },
                {
                  round: 2,
                  experiment_id: 2,
                  valid: true,
                  primary_score: 0.75,
                  effective_fps: 11.9,
                  peak_vram_mb: 260,
                  code_commit_hash: "def123456789",
                  axis_id: "data_and_training",
                  baseline_score: 0.78,
                  score_delta: -0.03,
                  promoted: false,
                  rolled_back: true,
                },
              ],
            },
            error: null,
            progress: 1,
            progress_message: "Done",
            cancel_requested: false,
            created_utc: "2026-01-01T00:00:00Z",
            started_utc: "2026-01-01T00:00:01Z",
            finished_utc: "2026-01-01T00:00:02Z",
          },
        ],
        total: 1,
        limit: 20,
        offset: 0,
      }),
    });

    const { container } = render(<App initialClientFactory={() => client} />);
    await waitFor(() => expect(screen.getByTestId("page-overview")).toBeInTheDocument());

    // Live CLI readiness & Web-Only badges visible in Overview & Topbar
    expect(await screen.findByTestId("topbar-cli-status")).toHaveTextContent("CLI: 1/2");
    expect(await screen.findByTestId("web-only-badge")).toHaveTextContent("WEB-ONLY");
    expect(await screen.findByTestId("overview-cli-readiness")).toHaveTextContent("agy:INSTALLED");

    // Locale toggle EN -> ZH -> EN
    expect(screen.getByTestId("topbar-breadcrumb")).toHaveTextContent("Overview");
    await user.click(screen.getByTestId("btn-locale-toggle"));
    expect(screen.getByTestId("topbar-breadcrumb")).toHaveTextContent("总览");
    expect(screen.getByTestId("web-only-badge")).toHaveTextContent("仅限网页端");
    await user.click(screen.getByTestId("btn-locale-toggle"));
    expect(screen.getByTestId("topbar-breadcrumb")).toHaveTextContent("Overview");

    // Navigate to Tracks Studio: Generational Comparison Panel + White-Box Axis Inspector
    await user.click(screen.getByTestId("nav-tracks"));
    expect(await screen.findByTestId("tracks-generational-comparison")).toBeInTheDocument();
    expect(screen.getByTestId("generational-comparison-table")).toHaveTextContent("PROMOTED");
    expect(screen.getByTestId("generational-comparison-table")).toHaveTextContent("ROLLED BACK");
    expect(screen.getByTestId("track-switch-track_a")).toHaveTextContent("LLM / VLM");
    expect(screen.getByTestId("track-switch-track_b")).toHaveTextContent("SAM 3");

    // External Repo modal reflects aligned training modes & paradigms + smoke/OOM/seed controls
    await user.click(screen.getByTestId("btn-open-external-modal"));
    const modal = await screen.findByTestId("external-repo-modal");
    expect(modal).toHaveTextContent("peft_qlora");
    expect(modal).toHaveTextContent("grpo");
    expect(screen.getByTestId("ext-smoke-entrypoint-input")).toBeInTheDocument();
    expect(screen.getByTestId("ext-min-delta-input")).toBeInTheDocument();
    expect(screen.getByTestId("ext-max-oom-retries-input")).toBeInTheDocument();
    expect(screen.getByTestId("ext-confirm-seeds-input")).toBeInTheDocument();
    await user.keyboard("{Escape}");

    await user.click(await screen.findByTestId("btn-inspect-axis-file-0-0"));
    const inspector = await screen.findByTestId("axis-file-inspector");
    expect(inspector).toHaveTextContent("EVOLVE-BLOCK: L1–L3");
    expect(inspector).toHaveTextContent("<script>alert(1)</script>");
    expect(container.querySelectorAll("script")).toHaveLength(0);
    await user.click(screen.getByTestId("btn-close-axis-inspector"));
    expect(screen.queryByTestId("axis-file-inspector")).not.toBeInTheDocument();
  });

  it("renders smoke, OOM backoff, multi-seed tags and active-learning hard-case feedback safely", async () => {
    const user = userEvent.setup();
    const client = buildPopulatedClient();
    client.listJobs = vi.fn().mockResolvedValue({
      items: [
        {
          job_id: "job-ext-feedback-1",
          kind: "external_repo_run",
          status: "succeeded",
          track_id: "track_b",
          benchmark_id: "sam3_concept_vision",
          request_payload: {},
          result_payload: {
            generations: [
              {
                generation: 1,
                axis_id: "data_and_training",
                baseline_score: 0.72,
                candidate_score: 0.86,
                score_delta: 0.14,
                promoted: true,
                rolled_back: false,
                commit_hash: "deadbeef12345678",
                reason: "Promoted",
                smoke_passed: true,
                oom_backoff_attempts: 1,
                seed_scores: [0.85, 0.87],
                metrics: { effective_fps: 24.5, peak_vram_mb: 8192 },
              },
            ],
            hard_case_feedback: {
              total_errors: 4,
              export_path: "external_repos/sam3_concept_vision/runs/hard_case_feedback.json",
              top_buckets: [
                {
                  bucket: "small_object_mask",
                  count: 3,
                  share: 0.75,
                  recommendation: "Collect higher-resolution crops.",
                },
              ],
              notes: "Aggregated feedback",
            },
          },
          error: null,
          progress: 1,
          progress_message: "Done",
          cancel_requested: false,
          created_utc: "2026-01-01T00:00:00Z",
          started_utc: "2026-01-01T00:00:01Z",
          finished_utc: "2026-01-01T00:00:02Z",
        },
      ],
      total: 1,
      limit: 20,
      offset: 0,
    });

    render(<App initialClientFactory={() => client} />);
    await waitFor(() => expect(screen.getByTestId("page-overview")).toBeInTheDocument());
    await user.click(screen.getByTestId("nav-tracks"));
    await user.click(await screen.findByTestId("track-switch-track_b"));
    const panel = await screen.findByTestId("tracks-generational-comparison");
    expect(panel).toHaveTextContent("SMOKE_OK");
    expect(panel).toHaveTextContent("OOM_BACKOFF(1)");
    expect(panel).toHaveTextContent("SEEDS(2)");
    const fb = await screen.findByTestId("tracks-generational-comparison-hard-case-feedback");
    expect(fb).toHaveTextContent("small_object_mask");
    expect(fb).toHaveTextContent("75.0%");
    expect(fb).toHaveTextContent("Collect higher-resolution crops.");
  });

  it("Batch 8 regressions: splitCommandArgs preserves quoted args, AppErrorBoundary recovers, and 401 Token Unlock unlocks session", async () => {
    // 1. Shell-quote-aware command argument splitting (DEF-044)
    expect(
      splitCommandArgs(`python "my dir/train.py" --tag 'two words' --out={metrics_path}`)
    ).toEqual(["python", "my dir/train.py", "--tag", "two words", "--out={metrics_path}"]);

    // 2. AppErrorBoundary catches render crash and recovers (DEF-025)
    let shouldThrow = true;
    function FlakyChild(): React.JSX.Element {
      if (shouldThrow) {
        throw new Error("boom-render-crash");
      }
      return <div data-testid="recovered-child">OK</div>;
    }
    const consoleErrorSpy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    try {
      const user = userEvent.setup();
      const { unmount } = render(
        <AppErrorBoundary>
          <FlakyChild />
        </AppErrorBoundary>
      );
      expect(screen.getByTestId("app-error-boundary")).toHaveTextContent("boom-render-crash");
      shouldThrow = false;
      await user.click(screen.getByTestId("btn-error-boundary-reset"));
      expect(screen.getByTestId("recovered-child")).toBeInTheDocument();
      unmount();
    } finally {
      consoleErrorSpy.mockRestore();
    }

    // 3. Token Unlock UI end-to-end unlock & lock flow (DEF-028, DEC-004=A)
    const user = userEvent.setup();
    const unauthorized = new RsiApiClientError({
      status: 401,
      code: "UNAUTHORIZED",
      message: "Bearer token required",
      requestId: "req-401-flow",
    });
    const baseClient = buildPopulatedClient();
    const authFactory = (getToken: () => string | null): RsiApiClient => {
      const guard = <T,>(fn: () => Promise<T>): Promise<T> =>
        getToken() === "valid-session-tok" ? fn() : Promise.reject(unauthorized);
      return {
        ...baseClient,
        verifyManifest: () => guard(() => baseClient.verifyManifest(true)),
        getConfig: () => guard(() => baseClient.getConfig()),
        getEnvStatus: () => guard(() => baseClient.getEnvStatus()),
        getTracks: () => guard(() => baseClient.getTracks()),
        listJobs: () => guard(() => baseClient.listJobs()),
      };
    };

    render(<App initialClientFactory={authFactory} />);
    expect(await screen.findByTestId("auth-token-unlock-panel")).toBeInTheDocument();

    await user.type(screen.getByTestId("auth-token-input"), "valid-session-tok");
    await user.click(screen.getByTestId("btn-auth-unlock-submit"));

    await waitFor(() => {
      expect(screen.queryByTestId("auth-token-unlock-panel")).not.toBeInTheDocument();
    });
    expect(await screen.findByTestId("page-overview")).toBeInTheDocument();

    // Locking active token session clears token and re-opens unlock panel
    await user.click(screen.getByTestId("btn-auth-token"));
    expect(await screen.findByTestId("auth-token-unlock-panel")).toBeInTheDocument();
  });
});
