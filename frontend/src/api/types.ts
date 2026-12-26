import type { components } from "./generated/schema";

export type SchemaComponents = components["schemas"];

export type ApiErrorDetail = SchemaComponents["ApiErrorDetail"];
export type ApiCostLedgerEntry = SchemaComponents["ApiCostLedgerEntry"];
export type AxisSpec = SchemaComponents["AxisSpec"];
export type BaselineRecord = SchemaComponents["BaselineRecord"];
export type BenchmarkSpec = SchemaComponents["BenchmarkSpec"];
export type CostSummaryResponse = SchemaComponents["CostSummaryResponse"];
export type EvolutionDiffTriplet = SchemaComponents["EvolutionDiffTriplet"];
export type ExperimentDetailRecord = SchemaComponents["ExperimentDetailRecord"];
export type ExperimentRecord = SchemaComponents["ExperimentRecord"];
export type ExternalInputContract = SchemaComponents["ExternalInputContract"];
export type ExternalOutputParserSpec = SchemaComponents["ExternalOutputParserSpec"];
export type ExternalRepoAnalyzeRequest = SchemaComponents["ExternalRepoAnalyzeRequest"];
export type ExternalRepoAnalyzeResponse = SchemaComponents["ExternalRepoAnalyzeResponse"];
export type ExternalRepoCodifyRequest = SchemaComponents["ExternalRepoCodifyRequest"];
export type ExternalRepoCodifyResponse = SchemaComponents["ExternalRepoCodifyResponse"];
export type ExternalRepoDeleteResponse = SchemaComponents["ExternalRepoDeleteResponse"];
export type ExternalRepoExportRequest = SchemaComponents["ExternalRepoExportRequest"];
export type ExternalRepoExportResponse = SchemaComponents["ExternalRepoExportResponse"];
export type ExternalRepoHoldoutRequest = SchemaComponents["ExternalRepoHoldoutRequest"];
export type ExternalRepoHoldoutResponse = SchemaComponents["ExternalRepoHoldoutResponse"];
export type ExternalRepoListResponse = SchemaComponents["ExternalRepoListResponse"];
export type ExternalRepoMountSpec = SchemaComponents["ExternalRepoMountSpec"];
export type ExternalRepoRunRequest = SchemaComponents["ExternalRepoRunRequest"];
export type ExternalRepoStatusItem = SchemaComponents["ExternalRepoStatusItem"];
export type ExternalRepoValidateRequest = SchemaComponents["ExternalRepoValidateRequest"];
export type ExternalRepoValidateResponse = SchemaComponents["ExternalRepoValidateResponse"];
export type ExternalResourceConstraints = SchemaComponents["ExternalResourceConstraints"];
export interface HardCaseFeedbackItem {
  bucket: string;
  count: number;
  share: number;
  recommendation: string;
}
export interface HardCaseFeedbackSummary {
  total_errors: number;
  top_buckets: HardCaseFeedbackItem[];
  export_path?: string | null;
  notes?: string;
}
export type FsmStateRecord = SchemaComponents["FsmStateRecord"];
export type HealthResponse = SchemaComponents["HealthResponse"];
export type JobCreateResponse = SchemaComponents["JobCreateResponse"];
export type JobRecord = SchemaComponents["JobRecord"];
export type KnowledgeIngestRequest = SchemaComponents["KnowledgeIngestRequest"];
export type KnowledgeSearchResponse = SchemaComponents["KnowledgeSearchResponse"];
export type KnowledgeStatsResponse = SchemaComponents["KnowledgeStatsResponse"];
export type ManifestVerifyRequest = SchemaComponents["ManifestVerifyRequest"];
export type ManifestVerifyResponse = SchemaComponents["ManifestVerifyResponse"];
export type MetaEvaluateRequest = SchemaComponents["MetaEvaluateRequest"];
export type MetaHarnessResponse = SchemaComponents["MetaHarnessResponse"];
export type MetaProposeRequest = SchemaComponents["MetaProposeRequest"];
export type MetaProposeResponse = SchemaComponents["MetaProposeResponse"];
export type MetaRevisionDecision = SchemaComponents["MetaRevisionDecision"];
export type MetaRevisionRecord = SchemaComponents["MetaRevisionRecord"];
export type MetaStateResponse = SchemaComponents["MetaStateResponse"];
export type ModelPricing = SchemaComponents["ModelPricing"];
export type ParetoDashboardResponse = SchemaComponents["ParetoDashboardResponse"];
export type ParetoFrontierGroup = SchemaComponents["ParetoFrontierGroup"];
export type RuntimeEnvStatusResponse = SchemaComponents["RuntimeEnvStatusResponse"];
export type SystemConfigSummaryResponse = SchemaComponents["SystemConfigSummaryResponse"];
export type TrackAxisFileResponse = SchemaComponents["TrackAxisFileResponse"];
export type TrackBaselineRequest = SchemaComponents["TrackBaselineRequest"];
export type TrackDetailResponse = SchemaComponents["TrackDetailResponse"];
export type TrackExportRequest = SchemaComponents["TrackExportRequest"];
export type TrackExportResponse = SchemaComponents["TrackExportResponse"];
export type TrackId = SchemaComponents["TrackId"];
export type TrackListResponse = SchemaComponents["TrackListResponse"];
export type TrackRunRequest = SchemaComponents["TrackRunRequest"];
export type TrackScheduleConfig = SchemaComponents["TrackScheduleConfig"];
export type TrackSpec = SchemaComponents["TrackSpec"];

export type PaginatedBaselineResponse = SchemaComponents["PaginatedResponse_BaselineRecord_"];
export type PaginatedExperimentResponse = SchemaComponents["PaginatedResponse_ExperimentRecord_"];
export type PaginatedJobResponse = SchemaComponents["PaginatedResponse_JobRecord_"];
export type PaginatedMetaRevisionResponse = SchemaComponents["PaginatedResponse_MetaRevisionRecord_"];

export type JobStatus = JobRecord["status"];
export type JobKind = JobRecord["kind"];
export type FsmStatus = FsmStateRecord["status"];
export type MetaDecisionKind = MetaRevisionDecision["decision"];

export interface ApiEnvelope<TData> {
  request_id: string;
  ok: boolean;
  data?: TData | null;
  error?: ApiErrorDetail | null;
  timestamp_utc: string;
}

export interface StreamTicketPayload {
  ticket: string;
  job_id: string;
  ttl_sec: number;
}
