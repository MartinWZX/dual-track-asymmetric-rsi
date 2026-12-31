import createClient from "openapi-fetch";
import type { paths } from "./generated/schema";
import type {
  ApiEnvelope,
  ApiErrorDetail,
  CostSummaryResponse,
  ExperimentDetailRecord,
  ExternalRepoAnalyzeRequest,
  ExternalRepoAnalyzeResponse,
  ExternalRepoCodifyRequest,
  ExternalRepoCodifyResponse,
  ExternalRepoDeleteResponse,
  ExternalRepoExportRequest,
  ExternalRepoExportResponse,
  ExternalRepoHoldoutRequest,
  ExternalRepoHoldoutResponse,
  ExternalRepoListResponse,
  ExternalRepoMountSpec,
  ExternalRepoRunRequest,
  ExternalRepoStatusItem,
  ExternalRepoValidateResponse,
  HealthResponse,
  JobCreateResponse,
  JobKind,
  JobRecord,
  JobStatus,
  KnowledgeIngestRequest,
  KnowledgeSearchResponse,
  KnowledgeStatsResponse,
  ManifestVerifyResponse,
  MetaEvaluateRequest,
  MetaHarnessResponse,
  MetaProposeRequest,
  MetaProposeResponse,
  MetaRevisionDecision,
  MetaStateResponse,
  PaginatedBaselineResponse,
  PaginatedExperimentResponse,
  PaginatedJobResponse,
  PaginatedMetaRevisionResponse,
  ParetoDashboardResponse,
  RuntimeEnvStatusResponse,
  StreamTicketPayload,
  SystemConfigSummaryResponse,
  TrackAxisFileResponse,
  TrackBaselineRequest,
  TrackDetailResponse,
  TrackExportRequest,
  TrackExportResponse,
  TrackId,
  TrackListResponse,
  TrackRunRequest,
} from "./types";

export class RsiApiClientError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly requestId: string;
  public readonly details: Record<string, unknown>;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    requestId: string;
    details?: Record<string, unknown>;
  }) {
    super(params.message);
    this.name = "RsiApiClientError";
    this.status = params.status;
    this.code = params.code;
    this.requestId = params.requestId;
    this.details = params.details ?? {};
  }
}

export function resolveApiBaseUrl(): string {
  const configured = (import.meta.env.VITE_API_BASE_URL ?? "").trim();
  if (!configured) {
    return "";
  }
  return configured.endsWith("/") ? configured.slice(0, -1) : configured;
}

export function isNonRetryableApiError(error: unknown): boolean {
  if (error instanceof RsiApiClientError) {
    return (
      error.status === 400 ||
      error.status === 401 ||
      error.status === 402 ||
      error.status === 403 ||
      error.status === 404 ||
      error.status === 409 ||
      error.status === 413 ||
      error.status === 422
    );
  }
  return false;
}

function asErrorEnvelope(value: unknown): ApiEnvelope<unknown> | null {
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const rec = value as Record<string, unknown>;
  if (typeof rec.ok === "boolean" && typeof rec.request_id === "string") {
    return value as ApiEnvelope<unknown>;
  }
  return null;
}

export function unwrapApiResponse<TData>(result: {
  data?: ApiEnvelope<TData>;
  error?: unknown;
  response: Response;
}): TData {
  const headerReqId = result.response.headers.get("X-Request-ID") ?? "";
  if (result.data !== undefined) {
    const env = result.data;
    if (env.ok && env.data !== undefined && env.data !== null) {
      return env.data;
    }
    const errDetail: ApiErrorDetail | null | undefined = env.error;
    throw new RsiApiClientError({
      status: result.response.status,
      code: errDetail?.code ?? "API_ERROR",
      message: errDetail?.message ?? "API returned an unsuccessful response",
      requestId: env.request_id || headerReqId,
      details: (errDetail?.details ?? {}) as Record<string, unknown>,
    });
  }

  const errEnv = asErrorEnvelope(result.error);
  if (errEnv && errEnv.error) {
    throw new RsiApiClientError({
      status: result.response.status,
      code: errEnv.error.code,
      message: errEnv.error.message,
      requestId: errEnv.request_id || headerReqId,
      details: (errEnv.error.details ?? {}) as Record<string, unknown>,
    });
  }

  const rawText =
    typeof result.error === "string"
      ? result.error
      : result.response.statusText || `HTTP ${result.response.status}`;

  throw new RsiApiClientError({
    status: result.response.status,
    code: `HTTP_${result.response.status || 0}`,
    message: rawText,
    requestId: headerReqId,
    details: {},
  });
}

export interface RsiApiClient {
  getHealth: () => Promise<HealthResponse>;
  getConfig: () => Promise<SystemConfigSummaryResponse>;
  getEnvStatus: () => Promise<RuntimeEnvStatusResponse>;
  verifyManifest: (checkOnly?: boolean) => Promise<ManifestVerifyResponse>;

  getTracks: () => Promise<TrackListResponse>;
  getTrackDetail: (trackId: TrackId) => Promise<TrackDetailResponse>;
  getTrackAxisFile: (
    trackId: TrackId,
    filePath: string,
    benchmarkId?: string
  ) => Promise<TrackAxisFileResponse>;
  runTrackBaseline: (trackId: TrackId, body: TrackBaselineRequest) => Promise<JobCreateResponse>;
  runTrackEvolution: (trackId: TrackId, body: TrackRunRequest) => Promise<JobCreateResponse>;
  exportTrackModel: (trackId: TrackId, body: TrackExportRequest) => Promise<TrackExportResponse>;

  listExperiments: (params?: {
    track_id?: TrackId;
    benchmark_id?: string;
    valid_only?: boolean;
    ab_arm?: "none" | "base" | "cand";
    limit?: number;
    offset?: number;
  }) => Promise<PaginatedExperimentResponse>;
  getExperimentDetail: (experimentId: number) => Promise<ExperimentDetailRecord>;
  listBaselines: (params?: {
    track_id?: TrackId;
    benchmark_id?: string;
    limit?: number;
    offset?: number;
  }) => Promise<PaginatedBaselineResponse>;
  listMetaRevisions: (params?: {
    track_id?: TrackId;
    benchmark_id?: string;
    limit?: number;
    offset?: number;
  }) => Promise<PaginatedMetaRevisionResponse>;
  getParetoDashboard: (params?: {
    track_id?: TrackId;
    benchmark_id?: string;
  }) => Promise<ParetoDashboardResponse>;
  getCostSummary: (params?: {
    utc_date?: string;
    provider?: string;
    limit?: number;
    offset?: number;
  }) => Promise<CostSummaryResponse>;

  getMetaState: () => Promise<MetaStateResponse>;
  getMetaHarness: (trackId: TrackId, ref?: string) => Promise<MetaHarnessResponse>;
  proposeMetaRevision: (body: MetaProposeRequest) => Promise<MetaProposeResponse>;
  evaluateMetaRevision: (body: MetaEvaluateRequest) => Promise<MetaRevisionDecision>;

  getKnowledgeStats: () => Promise<KnowledgeStatsResponse>;
  searchKnowledge: (params: {
    q?: string;
    track_id?: TrackId;
    limit?: number;
    offset?: number;
  }) => Promise<KnowledgeSearchResponse>;
  ingestKnowledge: (body: KnowledgeIngestRequest) => Promise<JobCreateResponse>;

  listJobs: (params?: {
    status?: JobStatus;
    kind?: JobKind;
    limit?: number;
    offset?: number;
  }) => Promise<PaginatedJobResponse>;
  getJob: (jobId: string) => Promise<JobRecord>;
  cancelJob: (jobId: string) => Promise<JobRecord>;
  createStreamTicket: (jobId: string) => Promise<StreamTicketPayload>;

  listExternalRepos: () => Promise<ExternalRepoListResponse>;
  analyzeExternalRepo: (body: ExternalRepoAnalyzeRequest) => Promise<ExternalRepoAnalyzeResponse>;
  codifyExternalRepo: (
    repoId: string,
    body?: ExternalRepoCodifyRequest
  ) => Promise<ExternalRepoCodifyResponse>;
  validateExternalRepo: (
    spec: ExternalRepoMountSpec,
    options?: { unlockCodified?: boolean }
  ) => Promise<ExternalRepoValidateResponse>;
  registerExternalRepo: (
    spec: ExternalRepoMountSpec,
    options?: { unlockCodified?: boolean }
  ) => Promise<ExternalRepoStatusItem>;
  deleteExternalRepo: (repoId: string) => Promise<ExternalRepoDeleteResponse>;
  runExternalRepo: (repoId: string, body: ExternalRepoRunRequest) => Promise<JobCreateResponse>;
  exportExternalRepo: (
    repoId: string,
    body: ExternalRepoExportRequest
  ) => Promise<ExternalRepoExportResponse>;
  runExternalRepoHoldout: (
    repoId: string,
    body: ExternalRepoHoldoutRequest
  ) => Promise<ExternalRepoHoldoutResponse>;
}

export function createRsiApiClient(options: {
  getToken: () => string | null;
  baseUrl?: string;
  fetchImpl?: typeof fetch;
}): RsiApiClient {
  const baseUrl = options.baseUrl ?? resolveApiBaseUrl();
  const client = createClient<paths>({
    baseUrl,
    ...(options.fetchImpl ? { fetch: options.fetchImpl } : {}),
  });

  function authHeaders(): Record<string, string> {
    const token = options.getToken()?.trim() ?? "";
    if (!token) {
      return {};
    }
    return { Authorization: `Bearer ${token}` };
  }

  return {
    async getHealth() {
      const res = await client.GET("/api/v1/health");
      return unwrapApiResponse(res as { data?: ApiEnvelope<HealthResponse>; error?: unknown; response: Response });
    },
    async getConfig() {
      const res = await client.GET("/api/v1/config", { headers: authHeaders() });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<SystemConfigSummaryResponse>; error?: unknown; response: Response }
      );
    },
    async getEnvStatus() {
      const res = await client.GET("/api/v1/env/status", { headers: authHeaders() });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<RuntimeEnvStatusResponse>; error?: unknown; response: Response }
      );
    },
    async verifyManifest(checkOnly = true) {
      const res = await client.POST("/api/v1/manifest/verify", {
        headers: authHeaders(),
        body: { check_only: checkOnly },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<ManifestVerifyResponse>; error?: unknown; response: Response }
      );
    },
    async getTracks() {
      const res = await client.GET("/api/v1/tracks", { headers: authHeaders() });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<TrackListResponse>; error?: unknown; response: Response }
      );
    },
    async getTrackDetail(trackId) {
      const res = await client.GET("/api/v1/tracks/{track_id}", {
        headers: authHeaders(),
        params: { path: { track_id: trackId } },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<TrackDetailResponse>; error?: unknown; response: Response }
      );
    },
    async getTrackAxisFile(trackId, filePath, benchmarkId) {
      const res = await client.GET("/api/v1/tracks/{track_id}/axis-file", {
        headers: authHeaders(),
        params: {
          path: { track_id: trackId },
          query: {
            file_path: filePath,
            ...(benchmarkId ? { benchmark_id: benchmarkId } : {}),
          },
        },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<TrackAxisFileResponse>; error?: unknown; response: Response }
      );
    },
    async runTrackBaseline(trackId, body) {
      const res = await client.POST("/api/v1/tracks/{track_id}/baseline", {
        headers: authHeaders(),
        params: { path: { track_id: trackId } },
        body,
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<JobCreateResponse>; error?: unknown; response: Response }
      );
    },
    async runTrackEvolution(trackId, body) {
      const res = await client.POST("/api/v1/tracks/{track_id}/run", {
        headers: authHeaders(),
        params: { path: { track_id: trackId } },
        body,
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<JobCreateResponse>; error?: unknown; response: Response }
      );
    },
    async exportTrackModel(trackId, body) {
      const res = await client.POST("/api/v1/tracks/{track_id}/export", {
        headers: authHeaders(),
        params: { path: { track_id: trackId } },
        body,
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<TrackExportResponse>; error?: unknown; response: Response }
      );
    },
    async listExperiments(params) {
      const res = await client.GET("/api/v1/ledger/experiments", {
        headers: authHeaders(),
        params: { query: params },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<PaginatedExperimentResponse>; error?: unknown; response: Response }
      );
    },
    async getExperimentDetail(experimentId) {
      const res = await client.GET("/api/v1/ledger/experiments/{experiment_id}", {
        headers: authHeaders(),
        params: { path: { experiment_id: experimentId } },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<ExperimentDetailRecord>; error?: unknown; response: Response }
      );
    },
    async listBaselines(params) {
      const res = await client.GET("/api/v1/ledger/baselines", {
        headers: authHeaders(),
        params: { query: params },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<PaginatedBaselineResponse>; error?: unknown; response: Response }
      );
    },
    async listMetaRevisions(params) {
      const res = await client.GET("/api/v1/ledger/meta-revisions", {
        headers: authHeaders(),
        params: { query: params },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<PaginatedMetaRevisionResponse>; error?: unknown; response: Response }
      );
    },
    async getParetoDashboard(params) {
      const res = await client.GET("/api/v1/ledger/pareto", {
        headers: authHeaders(),
        params: { query: params },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<ParetoDashboardResponse>; error?: unknown; response: Response }
      );
    },
    async getCostSummary(params) {
      const res = await client.GET("/api/v1/ledger/costs", {
        headers: authHeaders(),
        params: { query: params },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<CostSummaryResponse>; error?: unknown; response: Response }
      );
    },
    async getMetaState() {
      const res = await client.GET("/api/v1/meta/state", { headers: authHeaders() });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<MetaStateResponse>; error?: unknown; response: Response }
      );
    },
    async getMetaHarness(trackId, ref = "active") {
      const res = await client.GET("/api/v1/meta/harness/{track_id}", {
        headers: authHeaders(),
        params: { path: { track_id: trackId }, query: { ref } },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<MetaHarnessResponse>; error?: unknown; response: Response }
      );
    },
    async proposeMetaRevision(body) {
      const res = await client.POST("/api/v1/meta/propose", {
        headers: authHeaders(),
        body,
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<MetaProposeResponse>; error?: unknown; response: Response }
      );
    },
    async evaluateMetaRevision(body) {
      const res = await client.POST("/api/v1/meta/evaluate", {
        headers: authHeaders(),
        body,
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<MetaRevisionDecision>; error?: unknown; response: Response }
      );
    },
    async getKnowledgeStats() {
      const res = await client.GET("/api/v1/knowledge/stats", { headers: authHeaders() });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<KnowledgeStatsResponse>; error?: unknown; response: Response }
      );
    },
    async searchKnowledge(params) {
      const res = await client.GET("/api/v1/knowledge/search", {
        headers: authHeaders(),
        params: { query: params },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<KnowledgeSearchResponse>; error?: unknown; response: Response }
      );
    },
    async ingestKnowledge(body) {
      const res = await client.POST("/api/v1/knowledge/ingest", {
        headers: authHeaders(),
        body,
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<JobCreateResponse>; error?: unknown; response: Response }
      );
    },
    async listJobs(params) {
      const res = await client.GET("/api/v1/jobs", {
        headers: authHeaders(),
        params: { query: params },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<PaginatedJobResponse>; error?: unknown; response: Response }
      );
    },
    async getJob(jobId) {
      const res = await client.GET("/api/v1/jobs/{job_id}", {
        headers: authHeaders(),
        params: { path: { job_id: jobId } },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<JobRecord>; error?: unknown; response: Response }
      );
    },
    async cancelJob(jobId) {
      const res = await client.POST("/api/v1/jobs/{job_id}/cancel", {
        headers: authHeaders(),
        params: { path: { job_id: jobId } },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<JobRecord>; error?: unknown; response: Response }
      );
    },
    async createStreamTicket(jobId) {
      const res = await client.POST("/api/v1/jobs/{job_id}/stream-ticket", {
        headers: authHeaders(),
        params: { path: { job_id: jobId } },
      });
      const raw = unwrapApiResponse(
        res as { data?: ApiEnvelope<Record<string, unknown>>; error?: unknown; response: Response }
      );
      return {
        ticket: String(raw.ticket ?? ""),
        job_id: String(raw.job_id ?? jobId),
        ttl_sec: Number(raw.ttl_sec ?? 30),
      };
    },
    async listExternalRepos() {
      const res = await client.GET("/api/v1/external-repos", { headers: authHeaders() });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<ExternalRepoListResponse>; error?: unknown; response: Response }
      );
    },
    async analyzeExternalRepo(body) {
      const res = await client.POST("/api/v1/external-repos/analyze", {
        headers: authHeaders(),
        body,
      });
      return unwrapApiResponse(
        res as {
          data?: ApiEnvelope<ExternalRepoAnalyzeResponse>;
          error?: unknown;
          response: Response;
        }
      );
    },
    async codifyExternalRepo(repoId, body) {
      const res = await client.POST("/api/v1/external-repos/{repo_id}/codify", {
        headers: authHeaders(),
        params: { path: { repo_id: repoId } },
        body: body ?? { scaffold_missing_recipes: true, force_recodify: false },
      });
      return unwrapApiResponse(
        res as {
          data?: ApiEnvelope<ExternalRepoCodifyResponse>;
          error?: unknown;
          response: Response;
        }
      );
    },
    async validateExternalRepo(spec, options) {
      const res = await client.POST("/api/v1/external-repos/validate", {
        headers: authHeaders(),
        body: { spec, unlock_codified: options?.unlockCodified ?? false },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<ExternalRepoValidateResponse>; error?: unknown; response: Response }
      );
    },
    async registerExternalRepo(spec, options) {
      const res = await client.POST("/api/v1/external-repos/register", {
        headers: authHeaders(),
        body: { spec, unlock_codified: options?.unlockCodified ?? false },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<ExternalRepoStatusItem>; error?: unknown; response: Response }
      );
    },
    async deleteExternalRepo(repoId) {
      const res = await client.POST("/api/v1/external-repos/{repo_id}/delete", {
        headers: authHeaders(),
        params: { path: { repo_id: repoId } },
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<ExternalRepoDeleteResponse>; error?: unknown; response: Response }
      );
    },
    async runExternalRepo(repoId, body) {
      const res = await client.POST("/api/v1/external-repos/{repo_id}/run", {
        headers: authHeaders(),
        params: { path: { repo_id: repoId } },
        body,
      });
      return unwrapApiResponse(
        res as { data?: ApiEnvelope<JobCreateResponse>; error?: unknown; response: Response }
      );
    },
    async exportExternalRepo(repoId, body) {
      const res = await client.POST("/api/v1/external-repos/{repo_id}/export", {
        headers: authHeaders(),
        params: { path: { repo_id: repoId } },
        body,
      });
      return unwrapApiResponse(
        res as {
          data?: ApiEnvelope<ExternalRepoExportResponse>;
          error?: unknown;
          response: Response;
        }
      );
    },
    async runExternalRepoHoldout(repoId, body) {
      const res = await client.POST("/api/v1/external-repos/{repo_id}/holdout", {
        headers: authHeaders(),
        params: { path: { repo_id: repoId } },
        body,
      });
      return unwrapApiResponse(
        res as {
          data?: ApiEnvelope<ExternalRepoHoldoutResponse>;
          error?: unknown;
          response: Response;
        }
      );
    },
  };
}
