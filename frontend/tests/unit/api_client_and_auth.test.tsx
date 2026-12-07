import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  RsiApiClientError,
  createRsiApiClient,
  isNonRetryableApiError,
  unwrapApiResponse,
  type RsiApiClient,
} from "../../src/api/client";
import { App } from "../../src/App";

function jsonResponse(body: unknown, status = 200, reqId = "req-test-123"): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
      "X-Request-ID": reqId,
    },
  });
}

function makeMockApiClient(overrides: Partial<RsiApiClient> = {}): RsiApiClient {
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
      tracks: {},
      benchmarks: {},
      available_models: {},
      local_cli_agents: ["agy"],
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
    getTracks: vi.fn().mockResolvedValue({ tracks: [] }),
    getTrackDetail: vi.fn(),
    runTrackBaseline: vi.fn(),
    runTrackEvolution: vi.fn(),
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
    }),
    getMetaHarness: vi.fn().mockResolvedValue({ track_id: "track_a", ref: "active", files: {} }),
    proposeMetaRevision: vi.fn(),
    evaluateMetaRevision: vi.fn(),
    getKnowledgeStats: vi.fn().mockResolvedValue({
      db_exists: true,
      total_triplets: 4,
      triplets_by_track: { track_a: 2, track_b: 2 },
      latest_published_date: "2025-11-01",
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
    getJob: vi.fn(),
    cancelJob: vi.fn(),
    createStreamTicket: vi.fn(),
    ...overrides,
  };
}

describe("M23 API Client & Auth Gate", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  it("unwraps ApiResponse ok=true and throws RsiApiClientError on ok=false", () => {
    const okData = unwrapApiResponse({
      data: {
        request_id: "req-1",
        ok: true,
        data: { value: 42 },
        error: null,
        timestamp_utc: "2026-01-01T00:00:00Z",
      },
      response: jsonResponse({}, 200, "req-1"),
    });
    expect(okData).toEqual({ value: 42 });

    expect(() =>
      unwrapApiResponse({
        error: {
          request_id: "req-err-409",
          ok: false,
          data: null,
          error: {
            code: "JOB_CONFLICT",
            message: "Track locked",
            details: { active_job_id: "job-99" },
          },
          timestamp_utc: "2026-01-01T00:00:00Z",
        },
        response: jsonResponse({}, 409, "req-err-409"),
      })
    ).toThrowError(RsiApiClientError);

    expect(
      isNonRetryableApiError(
        new RsiApiClientError({ status: 401, code: "UNAUTHORIZED", message: "bad", requestId: "r1" })
      )
    ).toBe(true);
    expect(
      isNonRetryableApiError(
        new RsiApiClientError({ status: 502, code: "BAD_GATEWAY", message: "down", requestId: "r2" })
      )
    ).toBe(false);
  });

  it("attaches Authorization Bearer header via createRsiApiClient", async () => {
    const mockFetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const req = input instanceof Request ? input : new Request(input, init);
      const authHeader = req.headers.get("Authorization");
      if (authHeader !== "Bearer secret-tok") {
        return jsonResponse(
          {
            request_id: "req-401",
            ok: false,
            data: null,
            error: { code: "UNAUTHORIZED", message: "Invalid Bearer token", details: {} },
            timestamp_utc: "2026-01-01T00:00:00Z",
          },
          401,
          "req-401"
        );
      }
      return jsonResponse({
        request_id: "req-200",
        ok: true,
        data: {
          db_exists: true,
          total_triplets: 7,
          triplets_by_track: { track_a: 7 },
          latest_published_date: "2025-10-10",
        },
        error: null,
        timestamp_utc: "2026-01-01T00:00:00Z",
      });
    });

    const client = createRsiApiClient({
      getToken: () => "secret-tok",
      baseUrl: "https://api.example.com",
      fetchImpl: mockFetch as typeof fetch,
    });
    const stats = await client.getKnowledgeStats();
    expect(stats.total_triplets).toBe(7);
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it("requires GET /api/v1/config === 200 to unlock and verifies manifest once on unlock", async () => {
    const user = userEvent.setup();
    const getConfigMock = vi
      .fn()
      .mockRejectedValueOnce(
        new RsiApiClientError({
          status: 401,
          code: "UNAUTHORIZED",
          message: "Invalid Bearer token",
          requestId: "req-bad-tok",
        })
      )
      .mockResolvedValue({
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
        eval_seeds: [42],
        fixed_val_subset: true,
        eval_manifest_path: "eval_readonly/integrity_manifest.sha256",
        eval_manifest_anchor_sha256: "a".repeat(64),
        tracks: {},
        benchmarks: {},
        available_models: {},
        local_cli_agents: [],
      });

    const verifyManifestMock = vi.fn().mockResolvedValue({
      verified: true,
      manifest_path: "eval_readonly/integrity_manifest.sha256",
      anchor_sha256: "a".repeat(64),
      error_message: null,
    });

    const mockClient = makeMockApiClient({
      getConfig: getConfigMock,
      verifyManifest: verifyManifestMock,
    });

    render(<App initialClientFactory={() => mockClient} />);

    // Remains locked despite /health succeeding
    expect(await screen.findByTestId("auth-modal")).toBeInTheDocument();
    expect(await screen.findByText(/GATEWAY OK/)).toBeInTheDocument();

    await user.type(screen.getByTestId("auth-token-input"), "wrong-token");
    await user.click(screen.getByTestId("auth-submit-btn"));

    expect(await screen.findByTestId("error-banner")).toHaveTextContent("UNAUTHORIZED");
    expect(screen.getByTestId("auth-modal")).toBeInTheDocument();

    // Now supply valid token -> unlocks and triggers single manifest verification
    await user.clear(screen.getByTestId("auth-token-input"));
    await user.type(screen.getByTestId("auth-token-input"), "valid-token-123");
    await user.click(screen.getByTestId("auth-submit-btn"));

    await waitFor(() => {
      expect(screen.queryByTestId("auth-modal")).not.toBeInTheDocument();
    });
    expect(window.sessionStorage.getItem("rsi_api_token")).toBe("valid-token-123");
    expect(verifyManifestMock).toHaveBeenCalledTimes(1);

    // Clicking Lock clears sessionStorage and returns to AuthModal
    await user.click(screen.getByTestId("btn-lock-session"));
    expect(await screen.findByTestId("auth-modal")).toBeInTheDocument();
    expect(window.sessionStorage.getItem("rsi_api_token")).toBeNull();
  });
});
