import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  RsiApiClientError,
  type RsiApiClient,
} from "../../src/api/client";
import { App } from "../../src/App";
import { AuthProvider } from "../../src/state/auth";
import { LocaleProvider } from "../../src/state/i18n";
import { SseProvider } from "../../src/state/sseStore";
import { JobsStreamPage } from "../../src/pages/JobsStreamPage";
import { ParetoLedgerPage } from "../../src/pages/ParetoLedgerPage";
import { TracksStudioPage } from "../../src/pages/TracksStudioPage";
import { SseDrawer } from "../../src/components/SseDrawer";
import { GenerationalComparisonPanel } from "../../src/components/GenerationalComparisonPanel";
import type {
  ExternalRepoMountSpec,
  JobRecord,
} from "../../src/api/types";

vi.mock("echarts", () => ({
  init: vi.fn(() => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
  })),
}));

function makeJob(jobId: string, status: JobRecord["status"] = "succeeded"): JobRecord {
  return {
    job_id: jobId,
    kind: "track_run",
    status,
    track_id: "track_a",
    benchmark_id: "ci_mock_a",
    request_payload: { mock: true },
    result_payload: { rounds: [] },
    error: null,
    progress: 1.0,
    progress_message: "done",
    cancel_requested: false,
    created_utc: "2026-01-01T00:00:00Z",
    started_utc: "2026-01-01T00:00:01Z",
    finished_utc: "2026-01-01T00:00:02Z",
  };
}

function makeMockClient(overrides: Partial<RsiApiClient> = {}): RsiApiClient {
  return {
    getHealth: vi.fn().mockResolvedValue({
      status: "ok",
      version: "0.1.0",
      runtime_profile: "ci_mock",
      sandbox_mode: "subprocess_pgroup",
      auth_enabled: false,
      docs_enabled: false,
      web_only_operations: true,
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
      tracks: {},
      benchmarks: {},
      available_models: {},
      local_cli_agents: ["agy"],
      outer_coordinator_frozen: true,
      web_only_operations: true,
    }),
    getEnvStatus: vi.fn().mockResolvedValue({
      provider: "mock",
      local_cli_agent: "agy",
      openai_api_key_configured: false,
      anthropic_api_key_configured: false,
      api_base_url_configured: false,
      api_token_configured: false,
      sandbox_mode: "subprocess_pgroup",
      runtime_profile: "ci_mock",
      outer_coordinator_frozen: true,
      web_only_operations: true,
      gpu_available: false,
      local_cli_agents_available: {},
      local_cli_ready: false,
    }),
    verifyManifest: vi.fn().mockResolvedValue({
      verified: true,
      manifest_path: "eval_readonly/integrity_manifest.sha256",
      anchor_sha256: "a".repeat(64),
      error_message: null,
    }),
    getTracks: vi.fn().mockResolvedValue({ tracks: [] }),
    getTrackDetail: vi.fn().mockResolvedValue({
      spec: {
        track_id: "track_a",
        track_dir: "tracks/track_a_llm",
        runner_module: "tracks.track_a_llm.runner",
        harness_dir: "harnesses/track_a_llm",
        judge_module: "eval_readonly.judges.track_a_judge",
        baseline_runner_module: "eval_readonly.baselines.llm_baseline_runner",
        schedule_path: "configs/schedule_track_a.yaml",
      },
      schedule: {
        track_id: "track_a",
        max_cycles_per_axis: 1,
        axes: [
          {
            axis_id: "local_prompt_harness",
            description: "Layer 1",
            mutable_files: ["tracks/track_a_llm/local_prompt.md"],
          },
        ],
      },
      benchmarks: [
        {
          benchmark_id: "ci_mock_a",
          track_id: "track_a",
          tier: "ci_mock",
          inputs_path: "eval_readonly/datasets/ci_mock_inputs.jsonl",
          truth_path: "eval_readonly/datasets/ci_mock_truth.jsonl",
          max_vram_mb: 4096,
          min_fps: 5,
          description: "Mock LLM bench",
        },
      ],
      fsm_state: {
        track_id: "track_a",
        status: "IDLE",
        active_harness_commit: "a".repeat(40),
        pending_revision_id: null,
        ab_benchmark_id: null,
        base_harness_commit: null,
        cand_harness_commit: null,
        anchor_code_commit: null,
        anchor_frontier: 0,
        consecutive_rollbacks: 0,
        cooldown_remaining: 0,
        benchmark_axis_cursors: { ci_mock_a: 0 },
      },
    }),
    getTrackAxisFile: vi.fn().mockResolvedValue({
      track_id: "track_a",
      axis_id: "local_prompt_harness",
      file_path: "tracks/track_a_llm/local_prompt.md",
      commit_hash: "a".repeat(40),
      source_ref: "frontier-ci_mock_a",
      evolve_block_content: "prompt",
      full_content: "prompt",
      truncated: false,
    }),
    runTrackBaseline: vi.fn(),
    runTrackEvolution: vi.fn(),
    exportTrackModel: vi.fn(),
    listExperiments: vi.fn().mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 }),
    getExperimentDetail: vi.fn(),
    listBaselines: vi.fn().mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 }),
    listMetaRevisions: vi.fn().mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 }),
    getParetoDashboard: vi.fn().mockResolvedValue({ groups: [], markdown: "" }),
    getCostSummary: vi.fn().mockResolvedValue({
      total_cost_usd: 0,
      today_utc: "2026-01-01",
      today_cost_usd: 0,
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
          status: "IDLE",
          active_harness_commit: "abc123",
          consecutive_rollbacks: 0,
          cooldown_remaining: 0,
          anchor_frontier: 0,
          benchmark_axis_cursors: {},
        },
        track_b: {
          track_id: "track_b",
          status: "IDLE",
          active_harness_commit: "def456",
          consecutive_rollbacks: 0,
          cooldown_remaining: 0,
          anchor_frontier: 0,
          benchmark_axis_cursors: {},
        },
      },
      outer_coordinator_frozen: true,
    }),
    getMetaHarness: vi.fn().mockResolvedValue({ track_id: "track_a", ref: "active", files: {} }),
    proposeMetaRevision: vi.fn(),
    evaluateMetaRevision: vi.fn(),
    getKnowledgeStats: vi.fn().mockResolvedValue({
      db_exists: true,
      total_triplets: 0,
      triplets_by_track: {},
      latest_published_date: null,
    }),
    searchKnowledge: vi.fn().mockResolvedValue({
      query: "",
      track_id: null,
      triplets: [],
      total: 0,
      limit: 50,
      offset: 0,
    }),
    ingestKnowledge: vi.fn(),
    listJobs: vi.fn().mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 }),
    getJob: vi.fn().mockResolvedValue(makeJob("job-1")),
    cancelJob: vi.fn(),
    createStreamTicket: vi.fn(),
    listExternalRepos: vi.fn().mockResolvedValue({ repos: [] }),
    validateExternalRepo: vi.fn().mockResolvedValue({
      valid: true,
      repo_id: "analyzed_repo",
      mounted: true,
      warnings: [],
      errors: [],
    }),
    analyzeExternalRepo: vi.fn(),
    codifyExternalRepo: vi.fn(),
    registerExternalRepo: vi.fn(),
    deleteExternalRepo: vi.fn(),
    runExternalRepo: vi.fn(),
    exportExternalRepo: vi.fn(),
    runExternalRepoHoldout: vi.fn(),
    ...overrides,
  };
}

function makeTerminalSseResponse(jobId: string): Response {
  const encoder = new TextEncoder();
  const payload = `id: 1\nevent: succeeded\ndata: ${JSON.stringify({ job_id: jobId, status: "succeeded" })}\n\n`;
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

describe("Phase 2 TDD Red-Light Baseline (Frontend P0/P1)", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("DEF-002 (P0): JobsStreamPage does not infinitely reconnect and allows switching jobs", async () => {
    const user = userEvent.setup();
    const job1 = makeJob("job-1", "succeeded");
    const job2 = makeJob("job-2", "succeeded");
    const client = makeMockClient({
      listJobs: vi.fn().mockResolvedValue({ items: [job1, job2], total: 2, limit: 100, offset: 0 }),
      getJob: vi.fn().mockImplementation(async (id: string) => (id === "job-2" ? job2 : job1)),
    });

    const sseFetch = vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("job-2")) {
        return makeTerminalSseResponse("job-2");
      }
      return makeTerminalSseResponse("job-1");
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <LocaleProvider>
          <AuthProvider initialClientFactory={() => client}>
            <SseProvider fetchImpl={sseFetch as unknown as typeof fetch}>
              <JobsStreamPage initialSelectedJobId="job-1" />
            </SseProvider>
          </AuthProvider>
        </LocaleProvider>
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("job-queue-item-job-2")).toBeInTheDocument();
    });
    // Wait briefly to catch infinite reconnect storm on terminal job-1
    await new Promise((resolve) => setTimeout(resolve, 120));
    const job1CallsBeforeSwitch = sseFetch.mock.calls.filter((call) =>
      String(call[0]).includes("job-1")
    ).length;
    expect(job1CallsBeforeSwitch).toBeLessThanOrEqual(2);

    await user.click(screen.getByTestId("job-queue-item-job-2"));
    await waitFor(() => {
      expect(
        sseFetch.mock.calls.some((call) => String(call[0]).includes("job-2"))
      ).toBe(true);
    });
    // Ensure selection does not snap back to job-1
    await new Promise((resolve) => setTimeout(resolve, 80));
    const job1CallsAfterSwitch = sseFetch.mock.calls.filter((call) =>
      String(call[0]).includes("job-1")
    ).length;
    expect(job1CallsAfterSwitch).toBe(job1CallsBeforeSwitch);
  });

  it("DEF-018 (P1): TracksStudioPage Analyze preserves analyzed resource constraints on Validate", async () => {
    const user = userEvent.setup();
    const analyzedSpec: ExternalRepoMountSpec = {
      repo_id: "analyzed_vlm",
      track_id: "track_a",
      display_name: "Analyzed VLM",
      model_family: "llamafactory",
      github_url: "https://github.com/org/repo",
      local_path: "workspace/mounted_repos/analyzed_vlm",
      git_ref: "main",
      license_spdx: "Apache-2.0",
      train_entrypoint: ["python", "train.py"],
      smoke_entrypoint: null,
      smoke_timeout_sec: null,
      eval_entrypoint: null,
      eval_script_sha256: null,
      sealed_holdout_entrypoint: null,
      export_entrypoint: null,
      export_output_subdir: "exported_model",
      resource_constraints: {
        max_vram_mb: 12000,
        max_train_time_sec: null,
        min_effective_fps: null,
        max_hallucination_rate: 0.12,
        min_format_compliance_rate: 0.92,
        min_general_retention_score: 0.85,
        target_primary_score: 0.91,
        min_promotion_delta: 0.01,
        max_oom_retries: 3,
        confirm_seeds: [7, 11],
      },
      metrics_output_path: "metrics.json",
      metrics_mapping: {
        primary_score_key: "primary_score",
        train_loss_key: "train_loss",
        val_loss_key: "val_loss",
        effective_fps_key: "effective_fps",
        peak_vram_mb_key: "peak_vram_mb",
        error_buckets_key: "error_buckets",
        aux_metric_keys: [],
        higher_is_better: true,
      },
      input_contract: {
        dataset_dir: null,
        config_path: null,
        working_subdir: null,
        extra_placeholders: {},
        env_overrides: {},
      },
      output_parser: {
        format: "json",
        source: "file",
        regex_patterns: {},
        aggregation: "last",
        csv_delimiter: ",",
      },
      mutable_axes: [
        {
          axis_id: "data_and_training",
          description: "Layer 2",
          mutable_files: ["train.py"],
        },
      ],
      training_modes: ["peft_lora"],
      learning_paradigms: ["supervised"],
      train_timeout_sec: null,
      shared_cache_subdirs: {},
      constraints_hint: "",
      pipeline_status: "analyzed",
      codified_profile_sha256: null,
      enabled: true,
    };

    const validateSpy = vi.fn().mockResolvedValue({
      valid: true,
      repo_id: "analyzed_vlm",
      mounted: true,
      warnings: [],
      errors: [],
    });
    const client = makeMockClient({
      analyzeExternalRepo: vi.fn().mockResolvedValue({
        inspection: {
          repo_id: "analyzed_vlm",
          local_path: "workspace/mounted_repos/analyzed_vlm",
          detected_framework: "llamafactory",
          detected_license: "Apache-2.0",
          top_level_entries: ["train.py"],
          training_candidates: ["train.py"],
          config_candidates: [],
          cli_entry_points: [],
          entry_script_excerpts: {},
          config_excerpts: {},
          existing_recipe_files: [],
          dependency_hints: [],
          readme_excerpt: "",
        },
        plan: {
          recommended_track: "track_a",
          model_family: "llamafactory",
          detected_framework: "llamafactory",
          license_spdx: "Apache-2.0",
          suggested_spec: analyzedSpec,
          analysis_rationale: "Detected LLaMA-Factory",
          verification_checklist: [],
        },
      }),
      validateExternalRepo: validateSpy,
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <LocaleProvider>
          <AuthProvider initialClientFactory={() => client}>
            <SseProvider>
              <TracksStudioPage onNavigate={() => undefined} />
            </SseProvider>
          </AuthProvider>
        </LocaleProvider>
      </QueryClientProvider>
    );

    const openBtn = await screen.findByTestId("btn-open-external-modal");
    await user.click(openBtn);

    const repoInput = screen.getByTestId("ext-repo-id-input");
    await user.clear(repoInput);
    await user.type(repoInput, "analyzed_vlm");
    const pathInput = screen.getByTestId("ext-local-path-input");
    await user.clear(pathInput);
    await user.type(pathInput, "workspace/mounted_repos/analyzed_vlm");

    await user.click(screen.getByTestId("btn-analyze-ext"));
    await waitFor(() => {
      expect(client.analyzeExternalRepo).toHaveBeenCalledTimes(1);
    });

    await user.click(screen.getByTestId("btn-modal-validate-ext"));
    await waitFor(() => {
      expect(validateSpy).toHaveBeenCalledTimes(1);
    });

    const submittedSpec = validateSpy.mock.calls[0]?.[0] as ExternalRepoMountSpec;
    expect(submittedSpec.resource_constraints?.max_vram_mb).toBe(12000);
    expect(submittedSpec.resource_constraints?.min_promotion_delta).toBe(0.01);
    expect(submittedSpec.resource_constraints?.confirm_seeds).toEqual([7, 11]);
  });

  it("DEF-025 (P1): GenerationalComparisonPanel guards malformed top_buckets without crashing", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const client = makeMockClient();
    render(
      <QueryClientProvider client={qc}>
        <LocaleProvider>
          <AuthProvider initialClientFactory={() => client}>
            <GenerationalComparisonPanel
              title="Loss Repo"
              higherIsBetter={false}
              rows={[
                {
                  gen: 1,
                  axisId: "data_and_training",
                  baselineScore: 1.5,
                  candidateScore: 1.1,
                  scoreDelta: -0.4,
                  promoted: true,
                  rolledBack: false,
                  effectiveFps: 10,
                  peakVramMb: 1024,
                  trainLoss: 1.1,
                  valLoss: 1.1,
                  commitHash: "a".repeat(40),
                  notes: "improved loss",
                },
              ]}
              hardCaseFeedback={
                {
                  total_errors: 2,
                  top_buckets: undefined,
                  export_path: "runs/hard_case_feedback.json",
                  notes: "malformed payload test",
                } as unknown as {
                  total_errors: number;
                  top_buckets: Array<{
                    bucket: string;
                    count: number;
                    share: number;
                    recommendation: string;
                  }>;
                  export_path: string | null;
                  notes: string;
                }
              }
            />
          </AuthProvider>
        </LocaleProvider>
      </QueryClientProvider>
    );
    expect(screen.getByText("Loss Repo")).toBeInTheDocument();
  });

  it("DEF-028 (P1, DEC-004=A): App renders Token Unlock UI when backend returns 401", async () => {
    const unauthorizedErr = new RsiApiClientError({
      status: 401,
      code: "UNAUTHORIZED",
      message: "Missing Authorization Bearer header",
      requestId: "req-401",
    });
    const client = makeMockClient({
      verifyManifest: vi.fn().mockRejectedValue(unauthorizedErr),
      getConfig: vi.fn().mockRejectedValue(unauthorizedErr),
      getEnvStatus: vi.fn().mockRejectedValue(unauthorizedErr),
    });

    render(<App initialClientFactory={() => client} />);

    await waitFor(() => {
      expect(screen.getByTestId("auth-token-unlock-panel")).toBeInTheDocument();
    });
  });

  it("No-auth mode clearing an optional token does not trap the user in a locked modal", async () => {
    const user = userEvent.setup();
    const client = makeMockClient();

    render(<App initialClientFactory={() => client} />);
    expect(await screen.findByTestId("page-overview")).toBeInTheDocument();

    // Open optional token prompt, save a token, then click clear/logout
    await user.click(screen.getByTestId("btn-auth-token"));
    expect(await screen.findByTestId("auth-token-unlock-panel")).toBeInTheDocument();
    await user.type(screen.getByTestId("auth-token-input"), "optional-local-tok");
    await user.click(screen.getByTestId("btn-auth-unlock-submit"));
    await waitFor(() => {
      expect(screen.queryByTestId("auth-token-unlock-panel")).not.toBeInTheDocument();
    });

    // Clearing the token when backend has auth_enabled=false must stay unlocked
    await user.click(screen.getByTestId("btn-auth-token"));
    await waitFor(() => {
      expect(screen.queryByTestId("auth-token-unlock-panel")).not.toBeInTheDocument();
    });
    expect(screen.getByTestId("page-overview")).toBeInTheDocument();
  });

  it("JobsStreamPage resolves higher_is_better=false from external repo spec on Structured Result", async () => {
    const user = userEvent.setup();
    const extJob: JobRecord = {
      job_id: "job-loss-1",
      kind: "external_repo_run",
      status: "succeeded",
      track_id: "track_a",
      benchmark_id: "llamafactory_llm_vlm",
      request_payload: { rounds: 1, mock: true },
      result_payload: {
        repo_id: "llamafactory_llm_vlm",
        track_id: "track_a",
        generations: [
          {
            generation: 1,
            axis_id: "data_and_training",
            baseline_score: 2.0,
            candidate_score: 1.5,
            score_delta: -0.5,
            promoted: true,
            rolled_back: false,
            commit_hash: "a".repeat(40),
            reason: "Lower eval_loss promoted",
          },
        ],
      },
      error: null,
      progress: 1.0,
      progress_message: "done",
      cancel_requested: false,
      created_utc: "2026-01-01T00:00:00Z",
      started_utc: "2026-01-01T00:00:01Z",
      finished_utc: "2026-01-01T00:00:02Z",
    };

    const client = makeMockClient({
      listJobs: vi.fn().mockResolvedValue({ items: [extJob], total: 1, limit: 100, offset: 0 }),
      getJob: vi.fn().mockResolvedValue(extJob),
      listExternalRepos: vi.fn().mockResolvedValue({
        repos: [
          {
            spec: {
              repo_id: "llamafactory_llm_vlm",
              track_id: "track_a",
              display_name: "LLaMA-Factory",
              model_family: "llamafactory",
              github_url: null,
              local_path: "workspace/mounted_repos/llamafactory_llm_vlm",
              git_ref: "main",
              license_spdx: "Apache-2.0",
              train_entrypoint: ["llamafactory-cli", "train", "{config_path}"],
              metrics_output_path: "trainer_log.jsonl",
              metrics_mapping: {
                primary_score_key: "eval_loss",
                higher_is_better: false,
              },
              mutable_axes: [
                { axis_id: "data_and_training", description: "d", mutable_files: ["train.yaml"] },
              ],
              training_modes: ["peft_lora"],
              learning_paradigms: ["supervised"],
              enabled: false,
            },
            mounted: false,
            valid: false,
            issues: [],
            is_builtin: true,
          },
        ],
      }),
    });

    const sseFetch = vi.fn().mockResolvedValue(makeTerminalSseResponse("job-loss-1"));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <LocaleProvider>
          <AuthProvider initialClientFactory={() => client}>
            <SseProvider fetchImpl={sseFetch as unknown as typeof fetch}>
              <JobsStreamPage initialSelectedJobId="job-loss-1" />
            </SseProvider>
          </AuthProvider>
        </LocaleProvider>
      </QueryClientProvider>
    );

    await user.click(await screen.findByTestId("job-tab-result"));
    const panel = await screen.findByTestId("job-generational-comparison");
    // Best baseline must pick lower eval_loss (1.5000, delta -0.5000) rather than higher (2.0000)
    expect(panel).toHaveTextContent("1.5000");
    expect(panel).toHaveTextContent("-0.5000");
  });

  it("TracksStudioPage edits eval/holdout entrypoints and enables Mock Holdout Eval when null", async () => {
    const user = userEvent.setup();
    const holdoutSpy = vi.fn().mockResolvedValue({
      repo_id: "demo_holdout_repo",
      passed: true,
      veto_reasons: [],
      metrics: { primary_score: 0.91, effective_fps: 24, peak_vram_mb: 1024, elapsed_sec: 1.2 },
      report_path: "workspace/external_repos/demo_holdout_repo/holdout_report.json",
    });
    const registerSpy = vi.fn().mockImplementation(async (spec: ExternalRepoMountSpec) => ({
      spec,
      mounted: false,
      valid: false,
      issues: [],
      is_builtin: false,
    }));
    const client = makeMockClient({
      listExternalRepos: vi.fn().mockResolvedValue({
        repos: [
          {
            spec: {
              repo_id: "demo_holdout_repo",
              track_id: "track_a",
              display_name: "Demo Holdout Repo",
              model_family: "qwen",
              github_url: null,
              local_path: "workspace/mounted_repos/demo_holdout_repo",
              git_ref: "main",
              license_spdx: "Apache-2.0",
              train_entrypoint: ["python", "train.py"],
              sealed_holdout_entrypoint: null,
              metrics_output_path: "metrics.json",
              metrics_mapping: { primary_score_key: "primary_score", higher_is_better: true },
              mutable_axes: [
                { axis_id: "data_and_training", description: "d", mutable_files: ["train.py"] },
              ],
              training_modes: ["peft_lora"],
              learning_paradigms: ["supervised"],
              enabled: true,
            },
            mounted: false,
            valid: false,
            issues: [],
            is_builtin: false,
          },
        ],
      }),
      runExternalRepoHoldout: holdoutSpy,
      registerExternalRepo: registerSpy,
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <LocaleProvider>
          <AuthProvider initialClientFactory={() => client}>
            <SseProvider>
              <TracksStudioPage onNavigate={() => undefined} />
            </SseProvider>
          </AuthProvider>
        </LocaleProvider>
      </QueryClientProvider>
    );

    const holdoutBtn = await screen.findByTestId("btn-external-holdout-demo_holdout_repo");
    await user.click(holdoutBtn);
    await waitFor(() => {
      expect(holdoutSpy).toHaveBeenCalledWith("demo_holdout_repo", {
        mock: true,
        confirm_live: false,
      });
    });

    await user.click(screen.getByTestId("btn-edit-ext-demo_holdout_repo"));
    const evalInput = await screen.findByTestId("ext-eval-entrypoint-input");
    const holdoutInput = screen.getByTestId("ext-holdout-entrypoint-input");
    await user.type(evalInput, "python eval.py --out {{metrics_path}");
    await user.type(holdoutInput, "python eval_holdout.py --out {{metrics_path}");
    await user.click(screen.getByTestId("btn-submit-ext-repo"));

    await waitFor(() => {
      expect(registerSpy).toHaveBeenCalledTimes(1);
    });
    const savedSpec = registerSpy.mock.calls[0]?.[0] as ExternalRepoMountSpec;
    expect(savedSpec.eval_entrypoint).toEqual(["python", "eval.py", "--out", "{metrics_path}"]);
    expect(savedSpec.sealed_holdout_entrypoint).toEqual([
      "python",
      "eval_holdout.py",
      "--out",
      "{metrics_path}",
    ]);
  });

  it("ParetoLedgerPage forwards ab_arm filter to API and resets filters cleanly", async () => {
    const user = userEvent.setup();
    const listExperimentsSpy = vi
      .fn()
      .mockResolvedValue({ items: [], total: 0, limit: 25, offset: 0 });
    const client = makeMockClient({ listExperiments: listExperimentsSpy });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <LocaleProvider>
          <AuthProvider initialClientFactory={() => client}>
            <SseProvider>
              <ParetoLedgerPage />
            </SseProvider>
          </AuthProvider>
        </LocaleProvider>
      </QueryClientProvider>
    );

    const armSelect = await screen.findByTestId("filter-ab-arm");
    await user.selectOptions(armSelect, "cand");

    await waitFor(() => {
      expect(listExperimentsSpy).toHaveBeenCalledWith(
        expect.objectContaining({ ab_arm: "cand", limit: 25, offset: 0 })
      );
    });

    const resetBtn = await screen.findByTestId("btn-reset-pareto-filters");
    await user.click(resetBtn);
    await waitFor(() => {
      expect((screen.getByTestId("filter-ab-arm") as HTMLSelectElement).value).toBe("");
    });
  });

  it("JobsStreamPage Reconnect re-opens selected job stream after SseDrawer Clear", async () => {
    const user = userEvent.setup();
    const job1 = makeJob("job-reconnect-1", "succeeded");
    const client = makeMockClient({
      listJobs: vi.fn().mockResolvedValue({ items: [job1], total: 1, limit: 100, offset: 0 }),
      getJob: vi.fn().mockResolvedValue(job1),
    });
    const sseFetch = vi
      .fn()
      .mockImplementation(async () => makeTerminalSseResponse("job-reconnect-1"));

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <LocaleProvider>
          <AuthProvider initialClientFactory={() => client}>
            <SseProvider fetchImpl={sseFetch as unknown as typeof fetch}>
              <JobsStreamPage initialSelectedJobId="job-reconnect-1" />
              <SseDrawer onOpenJobsPage={() => undefined} />
            </SseProvider>
          </AuthProvider>
        </LocaleProvider>
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(sseFetch.mock.calls.length).toBeGreaterThanOrEqual(1);
    });
    const callsBeforeClear = sseFetch.mock.calls.length;

    await user.click(await screen.findByTestId("sse-drawer-clear"));
    await user.click(screen.getByTestId("btn-job-reconnect"));

    await waitFor(() => {
      expect(sseFetch.mock.calls.length).toBeGreaterThan(callsBeforeClear);
    });
  });
});
