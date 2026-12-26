import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "../../src/App";
import { RsiApiClientError, type RsiApiClient } from "../../src/api/client";
import type { JobRecord, MetaStateResponse } from "../../src/api/types";

vi.mock("echarts", () => ({
  init: vi.fn(() => ({
    on: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
    setOption: vi.fn(),
  })),
}));

function makeSseFetch(eventsByJobId: Record<string, string[]>): typeof fetch {
  return vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
    const match = /\/api\/v1\/jobs\/([^/]+)\/events/.exec(url);
    const jobId = match?.[1] ? decodeURIComponent(match[1]) : "unknown";
    const frames = eventsByJobId[jobId] ?? [
      `id: 1\nevent: progress\ndata: ${JSON.stringify({
        event_id: 1,
        event_type: "progress",
        payload: { message: `Stream active for ${jobId}` },
      })}\n\n`,
      `id: 2\nevent: succeeded\ndata: ${JSON.stringify({
        event_id: 2,
        event_type: "succeeded",
        payload: { message: `Completed ${jobId}` },
      })}\n\n`,
    ];
    const encoder = new TextEncoder();
    return new Response(
      new ReadableStream<Uint8Array>({
        start(controller) {
          for (const frame of frames) {
            controller.enqueue(encoder.encode(frame));
          }
          controller.close();
        },
      }),
      { status: 200, headers: { "Content-Type": "text/event-stream" } }
    );
  }) as typeof fetch;
}

function createStatefulMockClient() {
  let trackAStatus: "IDLE" | "PENDING_AB_EVAL" = "IDLE";
  let jobCounter = 0;

  const trackADetail = {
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
        truth_path: "redacted",
        max_vram_mb: 4096,
        min_fps: 5,
        description: "Mock LLM bench",
      },
    ],
    fsm_state: {
      track_id: "track_a" as const,
      status: "IDLE" as const,
      active_harness_commit: "h-a-1",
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

  const trackBDetail = {
    spec: {
      track_id: "track_b" as const,
      track_dir: "tracks/track_b_vision",
      runner_module: "tracks.track_b_vision.runner",
      harness_dir: "harnesses/track_b_vision",
      judge_module: "eval_readonly.judges.track_b_judge",
      baseline_runner_module: "eval_readonly.baselines.vision_baseline_runner",
      schedule_path: "configs/schedule_track_b.yaml",
    },
    schedule: {
      track_id: "track_b" as const,
      max_cycles_per_axis: 1,
      axes: [
        {
          axis_id: "backbone_axis",
          mutable_files: ["tracks/track_b_vision/vision_arch.py"],
          description: "Vision backbone block schedule",
        },
      ],
    },
    benchmarks: [
      {
        benchmark_id: "ci_mock_b",
        track_id: "track_b" as const,
        tier: "ci_mock" as const,
        inputs_path: "eval_readonly/datasets/ci_mock_inputs.jsonl",
        truth_path: "redacted",
        max_vram_mb: 4096,
        min_fps: 5,
        description: "Mock Vision bench",
      },
    ],
    fsm_state: {
      track_id: "track_b" as const,
      status: "IDLE" as const,
      active_harness_commit: "h-b-1",
      pending_revision_id: null,
      ab_benchmark_id: null,
      base_harness_commit: null,
      cand_harness_commit: null,
      anchor_code_commit: null,
      anchor_frontier: 0.65,
      consecutive_rollbacks: 0,
      cooldown_remaining: 0,
      benchmark_axis_cursors: { ci_mock_b: 0 },
    },
  };

  const jobsMap = new Map<string, JobRecord>([
    [
      "job-hist-1",
      {
        job_id: "job-hist-1",
        kind: "track_run",
        status: "succeeded",
        track_id: "track_a",
        benchmark_id: "ci_mock_a",
        request_payload: { mock: true, rounds: 1 },
        result_payload: { rounds: [{ round: 1, experiment_id: 11, valid: true }] },
        error: null,
        progress: 1,
        progress_message: "Completed 1 round",
        cancel_requested: false,
        created_utc: "2026-01-01T00:00:00Z",
        started_utc: "2026-01-01T00:00:01Z",
        finished_utc: "2026-01-01T00:00:02Z",
      },
    ],
  ]);

  let lockedRunning = false;

  const client: RsiApiClient = {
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
      tracks: { track_a: trackADetail.spec, track_b: trackBDetail.spec },
      benchmarks: {
        ci_mock_a: trackADetail.benchmarks[0],
        ci_mock_b: trackBDetail.benchmarks[0],
      },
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
      outer_coordinator_frozen: true,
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
    getTracks: vi.fn().mockResolvedValue({ tracks: [trackADetail, trackBDetail] }),
    getTrackDetail: vi.fn().mockImplementation(async (tid) =>
      tid === "track_b" ? trackBDetail : trackADetail
    ),
    getTrackAxisFile: vi.fn().mockResolvedValue({
      track_id: "track_a",
      axis_id: "prompt_axis",
      file_path: "tracks/track_a_llm/local_prompt.md",
      source_ref: "baseline",
      content: "<!-- EVOLVE-BLOCK-START -->\nhello\n<!-- EVOLVE-BLOCK-END -->",
      evolve_block_content: "hello\n",
      evolve_start_line: 1,
      evolve_end_line: 3,
    }),
    runTrackBaseline: vi.fn().mockImplementation(async (tid, body) => {
      jobCounter += 1;
      const jobId = `job-base-${jobCounter}`;
      jobsMap.set(jobId, {
        job_id: jobId,
        kind: "track_baseline",
        status: "succeeded",
        track_id: tid,
        benchmark_id: body.benchmark_id,
        request_payload: body,
        result_payload: { baseline_id: 1, primary_score: 0.55 },
        error: null,
        progress: 1,
        progress_message: "Baseline finished",
        cancel_requested: false,
        created_utc: "2026-01-01T00:00:00Z",
        started_utc: "2026-01-01T00:00:01Z",
        finished_utc: "2026-01-01T00:00:02Z",
      });
      return {
        job_id: jobId,
        kind: "track_baseline",
        status: "queued",
        track_id: tid,
        benchmark_id: body.benchmark_id,
        created_utc: "2026-01-01T00:00:00Z",
      };
    }),
    runTrackEvolution: vi.fn().mockImplementation(async (tid, body) => {
      if (lockedRunning) {
        throw new RsiApiClientError({
          status: 409,
          code: "JOB_CONFLICT",
          message: `Track ${tid} already locked by job-run-2`,
          requestId: "req-409-lock",
          details: { active_job_id: "job-run-2", lock_key: `track:${tid}:${body.benchmark_id}` },
        });
      }
      lockedRunning = true;
      jobCounter += 1;
      const jobId = `job-run-${jobCounter}`;
      jobsMap.set(jobId, {
        job_id: jobId,
        kind: "track_run",
        status: "running",
        track_id: tid,
        benchmark_id: body.benchmark_id,
        request_payload: body,
        result_payload: null,
        error: null,
        progress: 0.3,
        progress_message: "Running evolution round 1",
        cancel_requested: false,
        created_utc: "2026-01-01T00:00:00Z",
        started_utc: "2026-01-01T00:00:01Z",
        finished_utc: null,
      });
      return {
        job_id: jobId,
        kind: "track_run",
        status: "queued",
        track_id: tid,
        benchmark_id: body.benchmark_id,
        created_utc: "2026-01-01T00:00:00Z",
      };
    }),
    listExperiments: vi.fn().mockImplementation(async (params) => {
      const all = Array.from({ length: 30 }, (_, i) => ({
        experiment_id: i + 1,
        track_id: i % 2 === 0 ? ("track_a" as const) : ("track_b" as const),
        benchmark_id: i % 2 === 0 ? "ci_mock_a" : "ci_mock_b",
        island_id: "island-0",
        axis_id: i % 2 === 0 ? "prompt_axis" : "backbone_axis",
        code_commit_hash: `code-${i + 1}`,
        harness_commit_hash: "h-a-1",
        eval_manifest_sha256: "b".repeat(64),
        config_sha256: "c".repeat(64),
        primary_score: 0.7 + i * 0.005,
        effective_fps: 10 + i * 0.2,
        peak_vram_mb: 512,
        vram_scope: "cpu_mock_zero" as const,
        valid: i !== 1,
        ab_arm: i === 2 ? ("cand" as const) : ("none" as const),
        meta_revision_id: null,
        created_utc: "2026-01-01T00:00:00Z",
      }));
      const filtered = all.filter((e) => {
        if (params?.track_id && e.track_id !== params.track_id) return false;
        if (params?.benchmark_id && e.benchmark_id !== params.benchmark_id) return false;
        if (params?.valid_only && !e.valid) return false;
        return true;
      });
      const offset = params?.offset ?? 0;
      const limit = params?.limit ?? 25;
      return {
        items: filtered.slice(offset, offset + limit),
        total: filtered.length,
        limit,
        offset,
      };
    }),
    getExperimentDetail: vi.fn().mockImplementation(async (expId) => ({
      experiment_id: expId,
      track_id: "track_a",
      benchmark_id: "ci_mock_a",
      island_id: "island-0",
      axis_id: "prompt_axis",
      code_commit_hash: `code-${expId}`,
      harness_commit_hash: "h-a-1",
      eval_manifest_sha256: "b".repeat(64),
      config_sha256: "c".repeat(64),
      primary_score: 0.85,
      effective_fps: 12.5,
      peak_vram_mb: 512,
      vram_scope: "cpu_mock_zero",
      valid: true,
      veto_reasons: [],
      error_buckets: { reasoning_count: 2 },
      applied_constraints_sha256: "d".repeat(64),
      ab_arm: "none",
      meta_revision_id: null,
      created_utc: "2026-01-01T00:00:00Z",
      is_frontier: true,
    })),
    listBaselines: vi.fn().mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 }),
    listMetaRevisions: vi.fn().mockResolvedValue({
      items: [
        {
          revision_id: 1,
          track_id: "track_a",
          benchmark_id: "ci_mock_a",
          decision: "ACCEPT_MERGE",
          k_base: 0.01,
          k_cand: 0.03,
          delta_k: 0.02,
          r_valid: 1.0,
          common_prefix_n: 2,
          new_status: "IDLE",
          new_active_harness_commit: "h-a-1",
          best_frontier_commit: "code-1",
          consecutive_rollbacks: 0,
          cooldown_remaining: 0,
          created_utc: "2026-01-01T00:00:00Z",
        },
      ],
      total: 1,
      limit: 50,
      offset: 0,
    }),
    getParetoDashboard: vi.fn().mockResolvedValue({ groups: [], markdown: "# Pareto Summary" }),
    getCostSummary: vi.fn().mockResolvedValue({
      total_cost_usd: 0.12,
      today_utc: "2026-01-01",
      today_cost_usd: 0.12,
      daily_budget_usd: 10,
      entries: [],
      total: 0,
      limit: 50,
      offset: 0,
    }),
    getMetaState: vi.fn().mockImplementation(async (): Promise<MetaStateResponse> => ({
      states: {
        track_a: {
          ...trackADetail.fsm_state,
          status: trackAStatus,
          pending_revision_id: trackAStatus === "PENDING_AB_EVAL" ? 2 : null,
          ab_benchmark_id: trackAStatus === "PENDING_AB_EVAL" ? "ci_mock_a" : null,
          base_harness_commit: trackAStatus === "PENDING_AB_EVAL" ? "h-a-1" : null,
          cand_harness_commit: trackAStatus === "PENDING_AB_EVAL" ? "h-a-2" : null,
        },
        track_b: trackBDetail.fsm_state,
      },
      outer_coordinator_frozen: true,
    })),
    getMetaHarness: vi.fn().mockImplementation(async (tid, ref) => ({
      track_id: tid,
      ref: ref ?? "active",
      files: {
        "system_prompt.md": `# ${tid} (${ref ?? "active"})\nLine 2`,
        "planner_policy.yaml": "max_steps: 4",
      },
    })),
    proposeMetaRevision: vi.fn().mockImplementation(async (body) => {
      trackAStatus = "PENDING_AB_EVAL";
      return {
        revision_id: 2,
        track_id: body.track_id,
        benchmark_id: body.benchmark_id,
        fsm_state: {
          ...trackADetail.fsm_state,
          status: "PENDING_AB_EVAL",
          pending_revision_id: 2,
          ab_benchmark_id: body.benchmark_id,
          base_harness_commit: "h-a-1",
          cand_harness_commit: "h-a-2",
        },
      };
    }),
    evaluateMetaRevision: vi.fn().mockImplementation(async (body) => {
      trackAStatus = "IDLE";
      return {
        revision_id: 2,
        track_id: body.track_id,
        benchmark_id: body.benchmark_id,
        decision: "ACCEPT_MERGE",
        k_base: 0.01,
        k_cand: 0.04,
        delta_k: 0.03,
        r_valid: 1.0,
        common_prefix_n: 2,
        new_status: "IDLE",
        new_active_harness_commit: "h-a-2",
        best_frontier_commit: "code-1",
        consecutive_rollbacks: 0,
        cooldown_remaining: 0,
      };
    }),
    getKnowledgeStats: vi.fn().mockResolvedValue({
      db_exists: true,
      total_triplets: 8,
      triplets_by_track: { track_a: 4, track_b: 4 },
      latest_published_date: "2025-12-01",
    }),
    searchKnowledge: vi.fn().mockImplementation(async (params) => ({
      query: params.q ?? "",
      track_id: params.track_id ?? null,
      triplets: [
        {
          triplet_id: "trip-1",
          track_id: "track_a",
          parent_node_id: "node-0",
          child_node_id: "node-1",
          axis_hint: "prompt_axis",
          problem_slice: `Matched ${params.q ?? "reasoning"}`,
          mechanism_delta: "Added step verification",
          expected_tradeoff: "Slightly more tokens",
          published_date: "2025-11-01",
        },
      ],
      total: 1,
      limit: 50,
      offset: 0,
    })),
    ingestKnowledge: vi.fn().mockImplementation(async (body) => {
      jobCounter += 1;
      const jobId = `job-ingest-${jobCounter}`;
      jobsMap.set(jobId, {
        job_id: jobId,
        kind: "knowledge_ingest",
        status: "succeeded",
        track_id: null,
        benchmark_id: null,
        request_payload: body,
        result_payload: {
          ingested_nodes: 8,
          ingested_triplets: 6,
          quarantined_post_cutoff_count: 2,
        },
        error: null,
        progress: 1,
        progress_message: "Ingested",
        cancel_requested: false,
        created_utc: "2026-01-01T00:00:00Z",
        started_utc: "2026-01-01T00:00:01Z",
        finished_utc: "2026-01-01T00:00:02Z",
      });
      return {
        job_id: jobId,
        kind: "knowledge_ingest",
        status: "queued",
        track_id: null,
        benchmark_id: null,
        created_utc: "2026-01-01T00:00:00Z",
      };
    }),
    listJobs: vi.fn().mockImplementation(async (params) => {
      const items = Array.from(jobsMap.values()).filter((j) =>
        params?.status ? j.status === params.status : true
      );
      return { items, total: items.length, limit: 100, offset: 0 };
    }),
    getJob: vi.fn().mockImplementation(async (jobId) => {
      const job = jobsMap.get(jobId);
      if (!job) {
        throw new RsiApiClientError({
          status: 404,
          code: "NOT_FOUND",
          message: "Job not found",
          requestId: "req-404",
        });
      }
      return job;
    }),
    cancelJob: vi.fn().mockImplementation(async (jobId) => {
      lockedRunning = false;
      const existing = jobsMap.get(jobId)!;
      const cancelled: JobRecord = {
        ...existing,
        status: "cancelled",
        cancel_requested: true,
        progress_message: "Cancelled by operator",
      };
      jobsMap.set(jobId, cancelled);
      return cancelled;
    }),
    createStreamTicket: vi.fn().mockResolvedValue({
      ticket: "tkt-1",
      job_id: "job-hist-1",
      ttl_sec: 30,
    }),
    listExternalRepos: vi.fn().mockResolvedValue({ repos: [] }),
    validateExternalRepo: vi.fn(),
    analyzeExternalRepo: vi.fn(),
    codifyExternalRepo: vi.fn(),
    registerExternalRepo: vi.fn(),
    deleteExternalRepo: vi.fn(),
    runExternalRepo: vi.fn(),
    exportTrackModel: vi.fn(),
    exportExternalRepo: vi.fn(),
    runExternalRepoHoldout: vi.fn(),
  };

  return client;
}

describe("Console Multi-Page Integration E2E", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("executes full operator journey across Overview, Knowledge, Tracks Studio, Pareto, Meta & Harness, and Jobs", async () => {
    const user = userEvent.setup();
    const client = createStatefulMockClient();
    const sseFetch = makeSseFetch({
      "job-run-2": [
        `id: 1\nevent: progress\ndata: ${JSON.stringify({
          event_id: 1,
          event_type: "progress",
          payload: { message: "alpha-step-frame" },
        })}\n\n`,
      ],
    });

    render(<App initialClientFactory={() => client} sseFetchImpl={sseFetch} />);

    // 1. Direct Entry (no login screen) + Shell Controls
    expect(await screen.findByTestId("page-overview")).toBeInTheDocument();
    expect(screen.queryByTestId("auth-modal")).not.toBeInTheDocument();

    await user.click(screen.getByTestId("btn-reverify-manifest"));
    await waitFor(() =>
      expect(screen.getByTestId("manifest-shield-badge")).toHaveTextContent("VERIFIED")
    );

    await user.click(screen.getByTestId("sidebar-toggle"));
    expect(screen.getByTestId("app-sidebar")).toHaveStyle({ width: "64px" });
    await user.click(screen.getByTestId("sidebar-toggle"));
    expect(screen.getByTestId("app-sidebar")).toHaveStyle({ width: "224px" });

    // 2. Overview KPIs + Quick Jump
    expect(await screen.findByTestId("kpi-knowledge")).toHaveTextContent("8");
    expect(screen.getByTestId("four-loop-matrix")).toBeInTheDocument();
    await user.click(screen.getByTestId("quick-nav-pareto"));
    expect(await screen.findByTestId("page-pareto")).toBeInTheDocument();

    // 3. Pareto & Ledger filters, pagination, and Experiment Detail Drawer
    expect(await screen.findByTestId("exp-row-1")).toBeInTheDocument();
    await user.click(screen.getByTestId("ledger-next-page"));
    expect(await screen.findByTestId("exp-row-26")).toBeInTheDocument();
    await user.click(screen.getByTestId("ledger-prev-page"));
    await user.click(await screen.findByTestId("exp-row-1"));
    const expDrawer = await screen.findByTestId("experiment-detail-drawer");
    expect(within(expDrawer).getByTestId("btn-copy-repro")).toBeInTheDocument();
    await user.click(screen.getByTestId("btn-close-exp-drawer"));

    // 4. Knowledge Ingest + Hyphenated FTS5 Search
    await user.click(screen.getByTestId("nav-knowledge"));
    await user.click(await screen.findByTestId("btn-knowledge-ingest"));
    expect(await screen.findByTestId("ingest-quarantine-banner")).toHaveTextContent(
      "quarantined_post_cutoff_count=2"
    );
    await user.click(screen.getByTestId("knowledge-tag-oom"));
    await user.clear(screen.getByTestId("knowledge-search-input"));
    await user.type(screen.getByTestId("knowledge-search-input"), "multi-hop-cot");
    await user.click(screen.getByTestId("btn-knowledge-search"));
    await waitFor(() =>
      expect(screen.getByTestId("knowledge-triplet-list")).toHaveTextContent("Matched multi-hop-cot")
    );

    // 5. Tracks Studio: Switch + Diagnostics + Run + 409 Lock Banner + Cancel via SSE Drawer
    await user.click(screen.getByTestId("nav-tracks"));
    await user.click(await screen.findByTestId("track-switch-track_b"));
    expect(await screen.findByTestId("track-axis-matrix")).toHaveTextContent("backbone_axis");
    await user.click(screen.getByTestId("track-switch-track_a"));
    await user.click(screen.getByTestId("btn-toggle-diagnostics"));
    expect(screen.getByText(/tracks\.track_a_llm\.runner/)).toBeInTheDocument();

    await user.click(screen.getByTestId("btn-run-evolution"));
    await waitFor(() =>
      expect(screen.getByTestId("sse-drawer-events")).toHaveTextContent("alpha-step-frame")
    );

    // Second click triggers 409 lock banner and Jump to Job works
    await user.click(screen.getByTestId("btn-run-evolution"));
    expect(await screen.findByTestId("conflict-lock-banner")).toBeInTheDocument();
    await user.click(screen.getByTestId("sse-drawer-cancel"));
    await waitFor(() => expect(client.cancelJob).toHaveBeenCalled());

    // 6. Outer Coordinator (Part 1 Frozen): frozen banner + disabled propose/evaluate + read-only harness viewer
    await user.click(screen.getByTestId("nav-meta"));
    expect(await screen.findByTestId("outer-frozen-banner")).toBeInTheDocument();
    expect(screen.getByTestId("btn-open-propose")).toBeDisabled();
    expect(screen.getByTestId("btn-meta-evaluate")).toBeDisabled();

    await user.click(screen.getByTestId("harness-file-planner_policy.yaml"));
    expect(screen.getByTestId("harness-code-viewer")).toHaveTextContent("max_steps: 4");

    // 7. Jobs & Stream Terminal: status filter, keyword filter, result tab, autoscroll
    await user.click(screen.getByTestId("nav-jobs"));
    await user.click(await screen.findByTestId("jobs-filter-succeeded"));
    await user.click(await screen.findByTestId("job-queue-item-job-hist-1"));
    await user.click(screen.getByTestId("job-tab-result"));
    expect(await screen.findByTestId("job-structured-result")).toHaveTextContent("Completed 1 round");
    await user.click(screen.getByTestId("job-tab-terminal"));
    await user.click(screen.getByTestId("btn-job-autoscroll"));
    expect(screen.getByTestId("btn-job-autoscroll")).toHaveTextContent("Auto-scroll: OFF");
  });
});
