import fs from "node:fs";
import path from "node:path";
import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "../../src/App";
import { createRsiApiClient, type RsiApiClient } from "../../src/api/client";
import {
  SSE_RING_BUFFER_CAP,
  appendToRingBuffer,
  connectJobSseStream,
  type JobStreamEntry,
} from "../../src/api/sse";

vi.mock("echarts", () => ({
  init: vi.fn(() => ({
    on: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
    setOption: vi.fn(),
  })),
}));

function buildRedteamApiClient(overrides: Partial<RsiApiClient> = {}): RsiApiClient {
  const xssPayload = `<script>window.__xssExecuted=true;</script><img src=x onerror="window.__xssImg=true">`;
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
          description: "Prompt optimization axis",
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
      available_models: {},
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
    getTracks: vi.fn().mockResolvedValue({ tracks: [trackDetailA] }),
    getTrackDetail: vi.fn().mockResolvedValue(trackDetailA),
    getTrackAxisFile: vi.fn(),
    runTrackBaseline: vi.fn(),
    runTrackEvolution: vi.fn(),
    listExperiments: vi.fn().mockResolvedValue({
      items: [
        {
          experiment_id: 901,
          track_id: "track_a",
          benchmark_id: "ci_mock_a",
          island_id: "island-0",
          axis_id: "prompt_axis",
          code_commit_hash: "code901",
          harness_commit_hash: "h-commit-1",
          eval_manifest_sha256: "b".repeat(64),
          config_sha256: "c".repeat(64),
          primary_score: 0.81,
          effective_fps: 11.2,
          peak_vram_mb: 256,
          vram_scope: "cpu_mock_zero",
          valid: false,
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
      experiment_id: 901,
      track_id: "track_a",
      benchmark_id: "ci_mock_a",
      island_id: "island-0",
      axis_id: "prompt_axis",
      code_commit_hash: "code901",
      harness_commit_hash: "h-commit-1",
      eval_manifest_sha256: "b".repeat(64),
      config_sha256: "c".repeat(64),
      primary_score: 0.81,
      effective_fps: 11.2,
      peak_vram_mb: 256,
      vram_scope: "cpu_mock_zero",
      valid: false,
      veto_reasons: [xssPayload],
      error_buckets: { [xssPayload]: 3 },
      applied_constraints_sha256: "d".repeat(64),
      ab_arm: "none",
      meta_revision_id: null,
      created_utc: "2026-01-01T00:00:00Z",
      is_frontier: false,
    }),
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
        track_a: trackDetailA.fsm_state,
        track_b: { ...trackDetailA.fsm_state, track_id: "track_b" },
      },
      outer_coordinator_frozen: true,
    }),
    getMetaHarness: vi.fn().mockResolvedValue({ track_id: "track_a", ref: "active", files: {} }),
    proposeMetaRevision: vi.fn(),
    evaluateMetaRevision: vi.fn(),
    getKnowledgeStats: vi.fn().mockResolvedValue({
      db_exists: true,
      total_triplets: 1,
      triplets_by_track: { track_a: 1 },
      latest_published_date: "2025-11-01",
    }),
    searchKnowledge: vi.fn().mockResolvedValue({
      query: "reasoning",
      track_id: null,
      triplets: [
        {
          triplet_id: "trip-xss-1",
          track_id: "track_a",
          parent_node_id: "n0",
          child_node_id: "n1",
          axis_hint: "prompt_axis",
          problem_slice: xssPayload,
          mechanism_delta: `delta ${xssPayload}`,
          expected_tradeoff: "none",
          published_date: "2025-10-01",
        },
      ],
      total: 1,
      limit: 50,
      offset: 0,
    }),
    ingestKnowledge: vi.fn(),
    listJobs: vi.fn().mockResolvedValue({
      items: [
        {
          job_id: "job-xss-1",
          kind: "track_run",
          status: "succeeded",
          track_id: "track_a",
          benchmark_id: "ci_mock_a",
          request_payload: { mock: true },
          result_payload: { note: xssPayload },
          error: null,
          progress: 1,
          progress_message: "done",
          cancel_requested: false,
          created_utc: "2026-01-01T00:00:00Z",
          started_utc: "2026-01-01T00:00:01Z",
          finished_utc: "2026-01-01T00:00:02Z",
        },
      ],
      total: 1,
      limit: 50,
      offset: 0,
    }),
    getJob: vi.fn().mockResolvedValue({
      job_id: "job-xss-1",
      kind: "track_run",
      status: "succeeded",
      track_id: "track_a",
      benchmark_id: "ci_mock_a",
      request_payload: { mock: true },
      result_payload: { note: xssPayload },
      error: null,
      progress: 1,
      progress_message: "done",
      cancel_requested: false,
      created_utc: "2026-01-01T00:00:00Z",
      started_utc: "2026-01-01T00:00:01Z",
      finished_utc: "2026-01-01T00:00:02Z",
    }),
    cancelJob: vi.fn(),
    createStreamTicket: vi.fn(),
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
    ...overrides,
  };
}

describe("Frontend Security Red-Team Suite", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("escapes XSS payloads in Knowledge lineage, Experiment drawer, and SSE log renderers with zero script execution", async () => {
    window.sessionStorage.setItem("rsi_api_token", "redteam-session-ok");
    const user = userEvent.setup();
    const xssMsg = `<script>window.__xssExecuted=true;</script><img src=x onerror="window.__xssImg=true">`;
    const sseFetch = vi.fn(async () => {
      const encoder = new TextEncoder();
      const frame =
        `id: 1\nevent: log\ndata: ${JSON.stringify({
          event_id: 1,
          event_type: "log",
          payload: { message: xssMsg },
        })}\n\n` +
        `id: 2\nevent: succeeded\ndata: ${JSON.stringify({
          event_id: 2,
          event_type: "succeeded",
          payload: { message: "finished" },
        })}\n\n`;
      return new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode(frame));
            controller.close();
          },
        }),
        { status: 200, headers: { "Content-Type": "text/event-stream" } }
      );
    });

    const client = buildRedteamApiClient();
    const { container } = render(
      React.createElement(App, {
        initialClientFactory: () => client,
        sseFetchImpl: sseFetch as typeof fetch,
      })
    );
    await waitFor(() => expect(screen.getByTestId("page-overview")).toBeInTheDocument());

    // 1. Knowledge lineage renderer escapes XSS
    await user.click(screen.getByTestId("nav-knowledge"));
    const tripletList = await screen.findByTestId("knowledge-triplet-list");
    expect(tripletList.textContent).toContain("<script>window.__xssExecuted=true;</script>");
    expect(container.querySelectorAll("script")).toHaveLength(0);
    expect(container.querySelectorAll("img[src='x']")).toHaveLength(0);

    // 2. Experiment detail drawer escapes XSS in veto_reasons & error_buckets
    await user.click(screen.getByTestId("nav-pareto"));
    await user.click(await screen.findByTestId("exp-row-901"));
    const drawer = await screen.findByTestId("experiment-detail-drawer");
    expect(drawer.textContent).toContain("<script>window.__xssExecuted=true;</script>");
    expect(container.querySelectorAll("script")).toHaveLength(0);

    // 3. SSE log renderer escapes XSS in terminal output
    await user.click(screen.getByTestId("btn-close-exp-drawer"));
    await user.click(screen.getByTestId("nav-jobs"));
    const terminal = await screen.findByTestId("job-terminal-output");
    await waitFor(() => expect(terminal.textContent).toContain("window.__xssExecuted=true"));
    expect(container.querySelectorAll("script")).toHaveLength(0);
    expect((window as unknown as Record<string, unknown>).__xssExecuted).toBeUndefined();
    expect((window as unknown as Record<string, unknown>).__xssImg).toBeUndefined();
  });

  it("enforces static security invariants: zero CDNs, dangerous sinks, localStorage, truth files, or copyleft lockfile", () => {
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

    const forbiddenPatterns = [
      "fonts.googleapis.com",
      "fonts.gstatic.com",
      "unpkg.com",
      "jsdelivr.net",
      "cdnjs.cloudflare.com",
      "dangerouslySetInnerHTML",
      "eval(",
      "new Function",
      "window.alert",
      "window.confirm",
      "window.prompt",
      "localStorage",
      "?token=",
      "?api_key=",
      "_truth.jsonl",
      "http://" + "127.0.0.1:",
      "http://" + "localhost:",
    ];

    for (const filePath of filesToScan) {
      const content = fs.readFileSync(filePath, "utf-8");
      for (const pattern of forbiddenPatterns) {
        expect(content, `Forbidden pattern ${pattern} in ${filePath}`).not.toContain(pattern);
      }
      expect(content, `console.log forbidden in ${filePath}`).not.toMatch(/console\.log\s*\(/);
    }

    // Lockfile compliance: < 2 MiB, npmjs registry only, zero copyleft
    const lockPath = path.join(frontendRoot, "package-lock.json");
    const lockStat = fs.statSync(lockPath);
    expect(lockStat.size).toBeLessThan(2 * 1024 * 1024);

    const lockJson = JSON.parse(fs.readFileSync(lockPath, "utf-8")) as {
      packages?: Record<string, { resolved?: string; license?: string }>;
    };
    const copyleftRe = /\b(GPL|AGPL|LGPL|SSPL|BUSL)\b/i;
    for (const [pkgName, meta] of Object.entries(lockJson.packages ?? {})) {
      if (meta.resolved) {
        expect(meta.resolved.startsWith("https://registry.npmjs.org/"), pkgName).toBe(true);
      }
      if (meta.license) {
        expect(meta.license, `Copyleft license on ${pkgName}`).not.toMatch(copyleftRe);
      }
    }
  });

  it("prevents token leakage into localStorage, URL query params, or console.log", async () => {
    const consoleSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const setItemSpy = vi.spyOn(Storage.prototype, "setItem");

    try {
      const client = buildRedteamApiClient();
      const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
        expect(url).not.toContain("token=");
        expect(url).not.toContain("api_key=");
        const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
        expect(headers.get("Authorization")).toBe("Bearer ephem-tok-val");
        return new Response(
          JSON.stringify({
            request_id: "r-ok",
            ok: true,
            data: {
              db_exists: true,
              total_triplets: 0,
              triplets_by_track: {},
              latest_published_date: null,
            },
            error: null,
            timestamp_utc: "2026-01-01T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      });

      const api = createRsiApiClient({
        getToken: () => "ephem-tok-val",
        baseUrl: "https://api.example.com",
        fetchImpl: fetchSpy as typeof fetch,
      });
      await api.getKnowledgeStats();

      render(React.createElement(App, { initialClientFactory: () => client }));
      expect(await screen.findByTestId("page-overview")).toBeInTheDocument();

      expect(window.location.search).toBe("");
      for (const call of consoleSpy.mock.calls) {
        expect(JSON.stringify(call)).not.toContain("ephem-tok-val");
      }
      for (const call of setItemSpy.mock.calls) {
        expect(JSON.stringify(call)).not.toContain("ephem-tok-val");
      }
      const ls = Reflect.get(window, "localStorage") as Storage;
      expect(ls.getItem("rsi_api_token")).toBeNull();
    } finally {
      consoleSpy.mockRestore();
      setItemSpy.mockRestore();
    }
  });

  it("prevents confirm_live bypass without run_budget_usd > 0 AND exact CONFIRM LIVE", async () => {
    window.sessionStorage.setItem("rsi_api_token", "redteam-session-ok");
    const user = userEvent.setup();
    const runTrackEvolution = vi.fn().mockResolvedValue({
      job_id: "job-live-ok",
      kind: "track_run",
      status: "queued",
      track_id: "track_a",
      benchmark_id: "ci_mock_a",
      created_utc: "2026-01-01T00:00:00Z",
    });
    const client = buildRedteamApiClient({ runTrackEvolution });

    render(React.createElement(App, { initialClientFactory: () => client }));
    await waitFor(() => expect(screen.getByTestId("page-overview")).toBeInTheDocument());

    await user.click(screen.getByTestId("nav-tracks"));
    await user.click(await screen.findByTestId("mode-switch-live"));
    expect(await screen.findByTestId("live-danger-modal")).toBeInTheDocument();

    const budgetInput = screen.getByTestId("live-budget-input");
    const phraseInput = screen.getByTestId("live-confirm-text-input");
    const submitBtn = screen.getByTestId("live-confirm-submit");

    // Wrong phrase + valid budget -> stays disabled
    await user.type(phraseInput, "confirm live");
    expect(submitBtn).toBeDisabled();

    // Valid phrase + zero budget -> stays disabled
    await user.clear(phraseInput);
    await user.type(phraseInput, "CONFIRM LIVE");
    await user.clear(budgetInput);
    await user.type(budgetInput, "0");
    expect(submitBtn).toBeDisabled();
    expect(runTrackEvolution).not.toHaveBeenCalled();

    // Negative budget -> stays disabled
    await user.clear(budgetInput);
    await user.type(budgetInput, "-1");
    expect(submitBtn).toBeDisabled();

    // Valid budget > 0 + CONFIRM LIVE -> enabled and passes confirm_live: true on submit
    await user.clear(budgetInput);
    await user.type(budgetInput, "0.5");
    expect(submitBtn).toBeEnabled();
    await user.click(submitBtn);
    await waitFor(() => expect(screen.queryByTestId("live-danger-modal")).not.toBeInTheDocument());

    await user.click(screen.getByTestId("btn-run-evolution"));
    await waitFor(() => expect(runTrackEvolution).toHaveBeenCalledTimes(1));
    expect(runTrackEvolution).toHaveBeenCalledWith(
      "track_a",
      expect.objectContaining({
        mock: false,
        confirm_live: true,
        run_budget_usd: 0.5,
      })
    );
  });

  it("bounds SSE log ring buffer strictly at <= 5,000 entries when ingesting 5,500+ events", async () => {
    let buffer: JobStreamEntry[] = [];
    for (let i = 1; i <= 5600; i += 1) {
      buffer = appendToRingBuffer(buffer, {
        key: `job-oom:seq:${i}`,
        seq: i,
        eventType: "log",
        jobId: "job-oom",
        createdUtc: "2026-01-01T00:00:00Z",
        payload: { message: `line ${i}` },
        rawData: String(i),
      });
    }
    expect(buffer).toHaveLength(SSE_RING_BUFFER_CAP);
    expect(buffer[0]?.seq).toBe(601);
    expect(buffer[buffer.length - 1]?.seq).toBe(5600);

    // Also test streaming 5,250 frames via connectJobSseStream
    let liveBuffer: JobStreamEntry[] = [];
    const encoder = new TextEncoder();
    const mockFetch = vi.fn(async () => {
      return new Response(
        new ReadableStream<Uint8Array>({
          start(controller) {
            let chunk = "";
            for (let i = 1; i <= 5250; i += 1) {
              chunk += `id: ${i}\nevent: log\ndata: {"event_id":${i},"event_type":"log","payload":{"n":${i}}}\n\n`;
              if (i % 500 === 0) {
                controller.enqueue(encoder.encode(chunk));
                chunk = "";
              }
            }
            if (chunk) {
              controller.enqueue(encoder.encode(chunk));
            }
            controller.enqueue(
              encoder.encode(
                `id: 5251\nevent: succeeded\ndata: {"event_id":5251,"event_type":"succeeded","payload":{}}\n\n`
              )
            );
            controller.close();
          },
        }),
        { status: 200, headers: { "Content-Type": "text/event-stream" } }
      );
    });

    await connectJobSseStream({
      jobId: "job-5250",
      token: "tok",
      mode: "bearer",
      fetchImpl: mockFetch as typeof fetch,
      signal: new AbortController().signal,
      onEntry: (entry) => {
        liveBuffer = appendToRingBuffer(liveBuffer, entry, SSE_RING_BUFFER_CAP);
      },
    });
    expect(liveBuffer).toHaveLength(5000);
    expect(liveBuffer[0]?.seq).toBe(252);
    expect(liveBuffer[liveBuffer.length - 1]?.seq).toBe(5251);
  });
});
