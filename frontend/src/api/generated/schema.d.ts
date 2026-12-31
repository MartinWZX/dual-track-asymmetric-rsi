/**
 * This file is auto-generated from docs/openapi.json via scripts/sync_api_types.mjs.
 * Do NOT edit manually; run `npm run gen:api` after OpenAPI changes.
 */
export interface paths {
    "/api/v1/config": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Config Summary
         * @description Return redacted effective system, benchmark, and pricing configuration.
         */
        get: operations["get_config_summary_api_v1_config_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/env/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Env Status
         * @description Return boolean-only credential and runtime environment status without secrets.
         */
        get: operations["get_env_status_api_v1_env_status_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/external-repos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List External Repos
         * @description List configured and user-registered external GitHub training repositories.
         */
        get: operations["list_external_repos_api_v1_external_repos_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/external-repos/analyze": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Analyze External Repo
         * @description Analyze a cloned training repo once via Part 1 Skill+CLI+Schema to route Track A/B.
         */
        post: operations["analyze_external_repo_api_v1_external_repos_analyze_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/external-repos/register": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Register External Repo
         * @description Register or update an external GitHub training repository mount specification.
         */
        post: operations["register_external_repo_api_v1_external_repos_register_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/external-repos/validate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Validate External Repo
         * @description Validate an external training repository mount spec without persisting it.
         */
        post: operations["validate_external_repo_api_v1_external_repos_validate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/external-repos/{repo_id}/codify": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Codify External Repo
         * @description Scaffold missing EVOLVE-BLOCK recipes, validate mount, and lock codified SHA-256.
         */
        post: operations["codify_external_repo_api_v1_external_repos__repo_id__codify_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/external-repos/{repo_id}/delete": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Delete External Repo
         * @description Delete a user-registered external repo (or revert an overridden built-in template).
         */
        post: operations["delete_external_repo_api_v1_external_repos__repo_id__delete_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/external-repos/{repo_id}/export": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Export External Repo
         * @description Directly export the converged external repository baseline model (no optimization).
         */
        post: operations["export_external_repo_api_v1_external_repos__repo_id__export_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/external-repos/{repo_id}/holdout": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Run External Repo Holdout
         * @description Run isolated sealed holdout evaluation strictly outside the optimization loop.
         */
        post: operations["run_external_repo_holdout_api_v1_external_repos__repo_id__holdout_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/external-repos/{repo_id}/run": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Run External Repo
         * @description Enqueue an async generational comparison run for a mounted external training repo.
         */
        post: operations["run_external_repo_api_v1_external_repos__repo_id__run_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Health
         * @description Sole public liveness and non-secret runtime posture probe.
         */
        get: operations["get_health_api_v1_health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/jobs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Jobs
         * @description List background jobs ordered by created_utc DESC.
         */
        get: operations["list_jobs_api_v1_jobs_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/jobs/{job_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Job
         * @description Return persisted status and result/error payload for a single job.
         */
        get: operations["get_job_api_v1_jobs__job_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/jobs/{job_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Cancel Job
         * @description Cooperatively cancel a queued or running job and terminate active subprocess trees.
         */
        post: operations["cancel_job_api_v1_jobs__job_id__cancel_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/jobs/{job_id}/events": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Stream Job Sse
         * @description Stream resumable SSE events for job_id honoring Last-Event-ID and ?after_seq=.
         */
        get: operations["stream_job_sse_api_v1_jobs__job_id__events_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/jobs/{job_id}/stream-ticket": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Create Stream Ticket
         * @description Issue a bounded single-use job-bound 30s ticket for EventSource SSE streaming.
         */
        post: operations["create_stream_ticket_api_v1_jobs__job_id__stream_ticket_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/knowledge/ingest": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Ingest Knowledge
         * @description Validate knowledge/ path containment synchronously and enqueue async ingest job.
         */
        post: operations["ingest_knowledge_api_v1_knowledge_ingest_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/knowledge/search": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Search Knowledge
         * @description Search indexed evolution-diff triplets via M7 safe token-quoted FTS5 retriever.
         */
        get: operations["search_knowledge_api_v1_knowledge_search_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/knowledge/stats": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Knowledge Stats
         * @description Return read-only summary counts of indexed SQLite FTS5 knowledge triplets.
         */
        get: operations["get_knowledge_stats_api_v1_knowledge_stats_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ledger/baselines": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Baselines
         * @description Return paginated M18 baseline records ordered by baseline_id DESC.
         */
        get: operations["list_baselines_api_v1_ledger_baselines_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ledger/costs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Cost Summary
         * @description Return daily/total API cost summary and paginated cost ledger entries.
         */
        get: operations["get_cost_summary_api_v1_ledger_costs_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ledger/experiments": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Experiments
         * @description Return paginated M18 experiments ordered by experiment_id DESC.
         */
        get: operations["list_experiments_api_v1_ledger_experiments_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ledger/experiments/{experiment_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Experiment Detail
         * @description Return full persisted experiment row with veto_reasons, error_buckets, and frontier flag.
         */
        get: operations["get_experiment_detail_api_v1_ledger_experiments__experiment_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ledger/meta-revisions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Meta Revisions
         * @description Return paginated M3/M18 paired A/B OLS meta-revision records.
         */
        get: operations["list_meta_revisions_api_v1_ledger_meta_revisions_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ledger/pareto": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Pareto Dashboard
         * @description Return structured Pareto frontier groups plus M18 SSOT Markdown dashboard.
         */
        get: operations["get_pareto_dashboard_api_v1_ledger_pareto_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/manifest/verify": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Verify Manifest
         * @description Invoke M16 verify_eval_manifest SSOT against eval_readonly/integrity_manifest.sha256.
         */
        post: operations["verify_manifest_api_v1_manifest_verify_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/meta/evaluate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Evaluate Meta Revision
         * @description Adjudicate a pending paired A/B harness revision via M3 zero-intercept OLS.
         */
        post: operations["evaluate_meta_revision_api_v1_meta_evaluate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/meta/harness/{track_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Meta Harness
         * @description Load read-only ref-pinned harness files from M2 HarnessRegistry.
         */
        get: operations["get_meta_harness_api_v1_meta_harness__track_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/meta/propose": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Propose Meta Revision
         * @description Propose an outer harness revision via M3 MetaEvolver (enters PENDING_AB_EVAL).
         */
        post: operations["propose_meta_revision_api_v1_meta_propose_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/meta/state": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Meta State
         * @description Return current M3/M18 FSM state keyed by TrackId.
         */
        get: operations["get_meta_state_api_v1_meta_state_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/tracks": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Tracks
         * @description Return dynamic track specifications, schedules, benchmarks, and FSM states.
         */
        get: operations["list_tracks_api_v1_tracks_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/tracks/{track_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Track Detail
         * @description Return dynamic track detail for a single registered track_id.
         */
        get: operations["get_track_detail_api_v1_tracks__track_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/tracks/{track_id}/axis-file": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Track Axis File
         * @description Read a white-box evolvable axis target file and locate its EVOLVE-BLOCK.
         */
        get: operations["get_track_axis_file_api_v1_tracks__track_id__axis_file_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/tracks/{track_id}/baseline": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Run Track Baseline
         * @description Enqueue an async frozen baseline evaluation job with live confirmation gate.
         */
        post: operations["run_track_baseline_api_v1_tracks__track_id__baseline_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/tracks/{track_id}/export": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Export Track Model
         * @description Directly export converged frontier artifacts for a track/benchmark (no optimization).
         */
        post: operations["export_track_model_api_v1_tracks__track_id__export_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/tracks/{track_id}/run": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Run Track Evolution
         * @description Enqueue an async bounded RSI evolution run job with live confirmation gate.
         */
        post: operations["run_track_evolution_api_v1_tracks__track_id__run_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /**
         * ApiCostLedgerEntry
         * @description Persisted row representation from M18 api_cost_ledger table.
         */
        ApiCostLedgerEntry: {
            /** Cache Read Tokens */
            cache_read_tokens: number;
            /** Cache Write Tokens */
            cache_write_tokens: number;
            /** Call Kind */
            call_kind: string;
            /** Cost Usd */
            cost_usd: number;
            /** Created Utc */
            created_utc: string;
            /** Id */
            id: number;
            /** Model */
            model: string;
            /** Output Tokens */
            output_tokens: number;
            /** Provider */
            provider: string;
            /** Uncached Input Tokens */
            uncached_input_tokens: number;
            /** Usage Estimated */
            usage_estimated: boolean;
            /** Utc Date */
            utc_date: string;
        };
        /**
         * ApiErrorDetail
         * @description Structured machine-readable API error payload.
         */
        ApiErrorDetail: {
            /** Code */
            code: string;
            /** Details */
            details?: {
                [key: string]: unknown;
            };
            /** Message */
            message: string;
        };
        /** ApiResponse[CostSummaryResponse] */
        ApiResponse_CostSummaryResponse_: {
            data?: components["schemas"]["CostSummaryResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[ExperimentDetailRecord] */
        ApiResponse_ExperimentDetailRecord_: {
            data?: components["schemas"]["ExperimentDetailRecord"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[ExternalRepoAnalyzeResponse] */
        ApiResponse_ExternalRepoAnalyzeResponse_: {
            data?: components["schemas"]["ExternalRepoAnalyzeResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[ExternalRepoCodifyResponse] */
        ApiResponse_ExternalRepoCodifyResponse_: {
            data?: components["schemas"]["ExternalRepoCodifyResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[ExternalRepoDeleteResponse] */
        ApiResponse_ExternalRepoDeleteResponse_: {
            data?: components["schemas"]["ExternalRepoDeleteResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[ExternalRepoExportResponse] */
        ApiResponse_ExternalRepoExportResponse_: {
            data?: components["schemas"]["ExternalRepoExportResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[ExternalRepoHoldoutResponse] */
        ApiResponse_ExternalRepoHoldoutResponse_: {
            data?: components["schemas"]["ExternalRepoHoldoutResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[ExternalRepoListResponse] */
        ApiResponse_ExternalRepoListResponse_: {
            data?: components["schemas"]["ExternalRepoListResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[ExternalRepoStatusItem] */
        ApiResponse_ExternalRepoStatusItem_: {
            data?: components["schemas"]["ExternalRepoStatusItem"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[ExternalRepoValidateResponse] */
        ApiResponse_ExternalRepoValidateResponse_: {
            data?: components["schemas"]["ExternalRepoValidateResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[HealthResponse] */
        ApiResponse_HealthResponse_: {
            data?: components["schemas"]["HealthResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[JobCreateResponse] */
        ApiResponse_JobCreateResponse_: {
            data?: components["schemas"]["JobCreateResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[JobRecord] */
        ApiResponse_JobRecord_: {
            data?: components["schemas"]["JobRecord"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[KnowledgeSearchResponse] */
        ApiResponse_KnowledgeSearchResponse_: {
            data?: components["schemas"]["KnowledgeSearchResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[KnowledgeStatsResponse] */
        ApiResponse_KnowledgeStatsResponse_: {
            data?: components["schemas"]["KnowledgeStatsResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[ManifestVerifyResponse] */
        ApiResponse_ManifestVerifyResponse_: {
            data?: components["schemas"]["ManifestVerifyResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[MetaHarnessResponse] */
        ApiResponse_MetaHarnessResponse_: {
            data?: components["schemas"]["MetaHarnessResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[MetaProposeResponse] */
        ApiResponse_MetaProposeResponse_: {
            data?: components["schemas"]["MetaProposeResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[MetaRevisionDecision] */
        ApiResponse_MetaRevisionDecision_: {
            data?: components["schemas"]["MetaRevisionDecision"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[MetaStateResponse] */
        ApiResponse_MetaStateResponse_: {
            data?: components["schemas"]["MetaStateResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[PaginatedResponse[BaselineRecord]] */
        ApiResponse_PaginatedResponse_BaselineRecord__: {
            data?: components["schemas"]["PaginatedResponse_BaselineRecord_"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[PaginatedResponse[ExperimentRecord]] */
        ApiResponse_PaginatedResponse_ExperimentRecord__: {
            data?: components["schemas"]["PaginatedResponse_ExperimentRecord_"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[PaginatedResponse[JobRecord]] */
        ApiResponse_PaginatedResponse_JobRecord__: {
            data?: components["schemas"]["PaginatedResponse_JobRecord_"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[PaginatedResponse[MetaRevisionRecord]] */
        ApiResponse_PaginatedResponse_MetaRevisionRecord__: {
            data?: components["schemas"]["PaginatedResponse_MetaRevisionRecord_"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[ParetoDashboardResponse] */
        ApiResponse_ParetoDashboardResponse_: {
            data?: components["schemas"]["ParetoDashboardResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[RuntimeEnvStatusResponse] */
        ApiResponse_RuntimeEnvStatusResponse_: {
            data?: components["schemas"]["RuntimeEnvStatusResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[SystemConfigSummaryResponse] */
        ApiResponse_SystemConfigSummaryResponse_: {
            data?: components["schemas"]["SystemConfigSummaryResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[TrackAxisFileResponse] */
        ApiResponse_TrackAxisFileResponse_: {
            data?: components["schemas"]["TrackAxisFileResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[TrackDetailResponse] */
        ApiResponse_TrackDetailResponse_: {
            data?: components["schemas"]["TrackDetailResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[TrackExportResponse] */
        ApiResponse_TrackExportResponse_: {
            data?: components["schemas"]["TrackExportResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[TrackListResponse] */
        ApiResponse_TrackListResponse_: {
            data?: components["schemas"]["TrackListResponse"] | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /** ApiResponse[dict[str, object]] */
        ApiResponse_dict_str__object__: {
            /** Data */
            data?: {
                [key: string]: unknown;
            } | null;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Ok */
            ok: boolean;
            /** Request Id */
            request_id: string;
            /** Timestamp Utc */
            timestamp_utc: string;
        };
        /**
         * AxisSpec
         * @description Single optimization axis with its exclusive mutable file whitelist.
         */
        AxisSpec: {
            /** Axis Id */
            axis_id: string;
            /**
             * Description
             * @default
             */
            description: string;
            /** Mutable Files */
            mutable_files: string[];
        };
        /**
         * BaselineRecord
         * @description Persisted row representation from M18 baselines table.
         */
        BaselineRecord: {
            /** Applied Constraints Sha256 */
            applied_constraints_sha256: string;
            /** Baseline Id */
            baseline_id: number;
            /** Baseline Name */
            baseline_name: string;
            /** Benchmark Id */
            benchmark_id: string;
            /** Code Commit Hash */
            code_commit_hash: string;
            /** Config Sha256 */
            config_sha256: string;
            /** Created Utc */
            created_utc: string;
            /** Effective Fps */
            effective_fps: number;
            /** Error Buckets */
            error_buckets?: {
                [key: string]: number;
            };
            /** Eval Manifest Sha256 */
            eval_manifest_sha256: string;
            /** Harness Commit Hash */
            harness_commit_hash: string;
            /** Peak Vram Mb */
            peak_vram_mb: number;
            /** Primary Score */
            primary_score: number;
            track_id: components["schemas"]["TrackId"];
            /** Valid */
            valid: boolean;
            /**
             * Veto Reasons
             * @default []
             */
            veto_reasons: string[];
            /**
             * Vram Scope
             * @enum {string}
             */
            vram_scope: "process_nvml" | "device_fallback" | "cpu_mock_zero";
        };
        /**
         * BenchmarkSpec
         * @description Extrapolation benchmark specification and hard Pareto veto thresholds.
         */
        BenchmarkSpec: {
            /** Benchmark Id */
            benchmark_id: string;
            /**
             * Description
             * @default
             */
            description: string;
            /** Inputs Path */
            inputs_path: string;
            /** Max Hallucination Rate */
            max_hallucination_rate?: number | null;
            /** Max Vram Mb */
            max_vram_mb: number;
            /** Min Format Compliance Rate */
            min_format_compliance_rate?: number | null;
            /** Min Fps */
            min_fps: number;
            /** Min General Retention Score */
            min_general_retention_score?: number | null;
            /**
             * Tier
             * @enum {string}
             */
            tier: "ci_mock" | "layer_a_lineage" | "layer_b_ood";
            track_id: components["schemas"]["TrackId"];
            /** Truth Path */
            truth_path: string;
        };
        /**
         * CostSummaryResponse
         * @description Aggregated API cost summary plus paginated cost ledger entries.
         */
        CostSummaryResponse: {
            /** Daily Budget Usd */
            daily_budget_usd: number;
            /**
             * Entries
             * @default []
             */
            entries: components["schemas"]["ApiCostLedgerEntry"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Today Cost Usd */
            today_cost_usd: number;
            /** Today Utc */
            today_utc: string;
            /** Total */
            total: number;
            /** Total Cost Usd */
            total_cost_usd: number;
        };
        /**
         * EvolutionDiffTriplet
         * @description Sanitized evolution-diff triplet indexed in SQLite FTS5.
         */
        EvolutionDiffTriplet: {
            /** Axis Hint */
            axis_hint: string;
            /** Child Node Id */
            child_node_id: string;
            /** Expected Tradeoff */
            expected_tradeoff: string;
            /** Mechanism Delta */
            mechanism_delta: string;
            /** Parent Node Id */
            parent_node_id: string;
            /** Problem Slice */
            problem_slice: string;
            /** Published Date */
            published_date: string;
            track_id: components["schemas"]["TrackId"];
            /** Triplet Id */
            triplet_id: string;
        };
        /**
         * ExperimentDetailRecord
         * @description Full persisted M18 experiment row with veto reasons, error buckets, and frontier flag.
         */
        ExperimentDetailRecord: {
            /**
             * Ab Arm
             * @default none
             * @enum {string}
             */
            ab_arm: "none" | "base" | "cand";
            /** Applied Constraints Sha256 */
            applied_constraints_sha256: string;
            /** Axis Id */
            axis_id: string;
            /** Benchmark Id */
            benchmark_id: string;
            /** Code Commit Hash */
            code_commit_hash: string;
            /** Config Sha256 */
            config_sha256: string;
            /** Created Utc */
            created_utc: string;
            /** Effective Fps */
            effective_fps: number;
            /** Error Buckets */
            error_buckets?: {
                [key: string]: number;
            };
            /** Eval Manifest Sha256 */
            eval_manifest_sha256: string;
            /** Experiment Id */
            experiment_id: number;
            /** Harness Commit Hash */
            harness_commit_hash: string;
            /**
             * Is Frontier
             * @default false
             */
            is_frontier: boolean;
            /** Island Id */
            island_id: string;
            /** Meta Revision Id */
            meta_revision_id?: number | null;
            /** Peak Vram Mb */
            peak_vram_mb: number;
            /** Primary Score */
            primary_score: number;
            track_id: components["schemas"]["TrackId"];
            /** Valid */
            valid: boolean;
            /**
             * Veto Reasons
             * @default []
             */
            veto_reasons: string[];
            /**
             * Vram Scope
             * @enum {string}
             */
            vram_scope: "process_nvml" | "device_fallback" | "cpu_mock_zero";
        };
        /**
         * ExperimentRecord
         * @description Persisted row representation from M18 experiments table.
         */
        ExperimentRecord: {
            /**
             * Ab Arm
             * @default none
             * @enum {string}
             */
            ab_arm: "none" | "base" | "cand";
            /** Axis Id */
            axis_id: string;
            /** Benchmark Id */
            benchmark_id: string;
            /** Code Commit Hash */
            code_commit_hash: string;
            /** Config Sha256 */
            config_sha256: string;
            /** Created Utc */
            created_utc: string;
            /** Effective Fps */
            effective_fps: number;
            /** Eval Manifest Sha256 */
            eval_manifest_sha256: string;
            /** Experiment Id */
            experiment_id: number;
            /** Harness Commit Hash */
            harness_commit_hash: string;
            /** Island Id */
            island_id: string;
            /** Meta Revision Id */
            meta_revision_id?: number | null;
            /** Peak Vram Mb */
            peak_vram_mb: number;
            /** Primary Score */
            primary_score: number;
            track_id: components["schemas"]["TrackId"];
            /** Valid */
            valid: boolean;
            /**
             * Vram Scope
             * @enum {string}
             */
            vram_scope: "process_nvml" | "device_fallback" | "cpu_mock_zero";
        };
        /**
         * ExternalInputContract
         * @description Declarative input/environment contract for a heterogeneous external training framework.
         */
        ExternalInputContract: {
            /** Config Path */
            config_path?: string | null;
            /** Dataset Dir */
            dataset_dir?: string | null;
            /** Env Overrides */
            env_overrides?: {
                [key: string]: string;
            };
            /** Extra Placeholders */
            extra_placeholders?: {
                [key: string]: string;
            };
            /** Working Subdir */
            working_subdir?: string | null;
        };
        /**
         * ExternalMetricsMapping
         * @description Maps parsed metric keys emitted by an external training repo into standardized metrics.
         */
        ExternalMetricsMapping: {
            /**
             * Aux Metric Keys
             * @default []
             */
            aux_metric_keys: string[];
            /** Concept Presence Acc Metric */
            concept_presence_acc_metric?: string | null;
            /** Dice Key */
            dice_key?: string | null;
            /**
             * Effective Fps Key
             * @default effective_fps
             */
            effective_fps_key: string | null;
            /**
             * Error Buckets Key
             * @default error_buckets
             */
            error_buckets_key: string;
            /** Format Compliance Key */
            format_compliance_key?: string | null;
            /** General Retention Key */
            general_retention_key?: string | null;
            /** Grounding Acc Metric */
            grounding_acc_metric?: string | null;
            /** Hallucination Rate Key */
            hallucination_rate_key?: string | null;
            /**
             * Higher Is Better
             * @default true
             */
            higher_is_better: boolean;
            /** Map50 95 Key */
            map50_95_key?: string | null;
            /** Map50 Key */
            map50_key?: string | null;
            /** Miou Key */
            miou_key?: string | null;
            /**
             * Peak Vram Mb Key
             * @default peak_vram_mb
             */
            peak_vram_mb_key: string | null;
            /**
             * Primary Score Key
             * @default primary_score
             */
            primary_score_key: string;
            /** Retrieval Recall At K Metric */
            retrieval_recall_at_k_metric?: string | null;
            /** Top1 Acc Key */
            top1_acc_key?: string | null;
            /** Top5 Acc Key */
            top5_acc_key?: string | null;
            /**
             * Train Loss Key
             * @default train_loss
             */
            train_loss_key: string;
            /**
             * Val Loss Key
             * @default val_loss
             */
            val_loss_key: string;
        };
        /**
         * ExternalOutputParserSpec
         * @description Declarative parser specification for native training framework metric outputs.
         */
        ExternalOutputParserSpec: {
            /**
             * Aggregation
             * @default last
             * @enum {string}
             */
            aggregation: "last" | "max" | "min";
            /**
             * Csv Delimiter
             * @default ,
             */
            csv_delimiter: string;
            /**
             * Format
             * @default json
             * @enum {string}
             */
            format: "json" | "jsonl_last" | "csv_last_row" | "yaml" | "regex_log";
            /** Regex Patterns */
            regex_patterns?: {
                [key: string]: string;
            };
            /**
             * Source
             * @default file
             * @enum {string}
             */
            source: "file" | "train_log" | "eval_log" | "combined_logs";
        };
        /**
         * ExternalRepoAnalyzeRequest
         * @description Request for Part 1 Skill+CLI+Schema analysis of a mounted training repository.
         */
        ExternalRepoAnalyzeRequest: {
            /** Cli Agent */
            cli_agent?: string | null;
            /**
             * Confirm Live
             * @default false
             */
            confirm_live: boolean;
            /** Github Url */
            github_url?: string | null;
            /** Local Path */
            local_path: string;
            /**
             * Mock
             * @default true
             */
            mock: boolean;
            /** Model */
            model?: string | null;
            /** Provider */
            provider?: ("mock" | "openai" | "anthropic" | "local_cli") | null;
            /** Repo Id */
            repo_id?: string | null;
            /**
             * Run Budget Usd
             * @default 0
             */
            run_budget_usd: number;
            /**
             * User Prompt
             * @default
             */
            user_prompt: string;
        };
        /**
         * ExternalRepoAnalyzeResponse
         * @description Result of Part 1 repository analysis routing the repo to Track A or Track B.
         */
        ExternalRepoAnalyzeResponse: {
            /**
             * Already Codified
             * @default false
             */
            already_codified: boolean;
            /** Codified Profile Sha256 */
            codified_profile_sha256?: string | null;
            inspection: components["schemas"]["ExternalRepoInspectionSummary"];
            plan: components["schemas"]["ExternalRepoOnboardingPlan"];
        };
        /**
         * ExternalRepoCodifyRequest
         * @description Request to scaffold missing EVOLVE-BLOCK recipes and lock a verified repo pipeline.
         */
        ExternalRepoCodifyRequest: {
            /**
             * Force Recodify
             * @default false
             */
            force_recodify: boolean;
            /**
             * Scaffold Missing Recipes
             * @default true
             */
            scaffold_missing_recipes: boolean;
        };
        /**
         * ExternalRepoCodifyResponse
         * @description Result of codifying and locking an external repo training pipeline.
         */
        ExternalRepoCodifyResponse: {
            /** Codified Profile Sha256 */
            codified_profile_sha256: string;
            /**
             * Created Files
             * @default []
             */
            created_files: string[];
            /**
             * Pipeline Status
             * @enum {string}
             */
            pipeline_status: "draft" | "analyzed" | "codified_locked";
            /** Repo Id */
            repo_id: string;
            spec: components["schemas"]["ExternalRepoMountSpec"];
        };
        /**
         * ExternalRepoDeleteResponse
         * @description Outcome of deleting a user-registered external training repository.
         */
        ExternalRepoDeleteResponse: {
            /** Deleted */
            deleted: boolean;
            /** Repo Id */
            repo_id: string;
            /**
             * Restored Builtin
             * @default false
             */
            restored_builtin: boolean;
        };
        /**
         * ExternalRepoExportRequest
         * @description Request to directly export the converged external repository baseline model.
         */
        ExternalRepoExportRequest: {
            /**
             * Confirm Live
             * @default false
             */
            confirm_live: boolean;
            /**
             * Export Format
             * @default native
             * @enum {string}
             */
            export_format: "native" | "onnx" | "safetensors" | "gguf";
            /**
             * Mock
             * @default true
             */
            mock: boolean;
            /** Output Subdir */
            output_subdir?: string | null;
        };
        /**
         * ExternalRepoExportResponse
         * @description Outcome of directly exporting converged external repository model artifacts.
         */
        ExternalRepoExportResponse: {
            /** Commit Hash */
            commit_hash: string;
            /** Export Dir */
            export_dir: string;
            /**
             * Export Format
             * @enum {string}
             */
            export_format: "native" | "onnx" | "safetensors" | "gguf";
            /**
             * Exported Files
             * @default []
             */
            exported_files: string[];
            /** Manifest Sha256 */
            manifest_sha256: string;
            /** Mock */
            mock: boolean;
            /**
             * Notes
             * @default
             */
            notes: string;
            /** Repo Id */
            repo_id: string;
            track_id: components["schemas"]["TrackId"];
        };
        /**
         * ExternalRepoHoldoutRequest
         * @description Request to run isolated sealed holdout evaluation outside the optimization loop.
         */
        ExternalRepoHoldoutRequest: {
            /**
             * Confirm Live
             * @default false
             */
            confirm_live: boolean;
            /**
             * Mock
             * @default true
             */
            mock: boolean;
        };
        /**
         * ExternalRepoHoldoutResponse
         * @description Outcome of isolated sealed holdout verification on the converged baseline model.
         */
        ExternalRepoHoldoutResponse: {
            /** Commit Hash */
            commit_hash: string;
            metrics: components["schemas"]["ExternalTrainingMetrics"];
            /** Mock */
            mock: boolean;
            /**
             * Notes
             * @default
             */
            notes: string;
            /** Passed */
            passed: boolean;
            /** Repo Id */
            repo_id: string;
            /** Report Path */
            report_path: string;
            track_id: components["schemas"]["TrackId"];
            /**
             * Veto Reasons
             * @default []
             */
            veto_reasons: string[];
        };
        /**
         * ExternalRepoInspectionSummary
         * @description Privacy-safe structural metadata extracted from a mounted training repository.
         */
        ExternalRepoInspectionSummary: {
            /**
             * Cli Entry Points
             * @default []
             */
            cli_entry_points: string[];
            /**
             * Config Candidates
             * @default []
             */
            config_candidates: string[];
            /** Config Excerpts */
            config_excerpts?: {
                [key: string]: string;
            };
            /**
             * Dependency Hints
             * @default []
             */
            dependency_hints: string[];
            /**
             * Detected License
             * @default Unknown
             */
            detected_license: string;
            /** Entry Script Excerpts */
            entry_script_excerpts?: {
                [key: string]: string;
            };
            /**
             * Existing Recipe Files
             * @default []
             */
            existing_recipe_files: string[];
            /** Github Url */
            github_url?: string | null;
            /** Local Path */
            local_path: string;
            /**
             * Readme Excerpt
             * @default
             */
            readme_excerpt: string;
            /** Repo Id Hint */
            repo_id_hint: string;
            /**
             * Top Level Entries
             * @default []
             */
            top_level_entries: string[];
            /**
             * Training Candidates
             * @default []
             */
            training_candidates: string[];
        };
        /**
         * ExternalRepoListResponse
         * @description All configured and user-registered external training repositories.
         */
        ExternalRepoListResponse: {
            /**
             * Repos
             * @default []
             */
            repos: components["schemas"]["ExternalRepoStatusItem"][];
        };
        /**
         * ExternalRepoMountSpec
         * @description Declarative mount specification for an external GitHub training repository.
         */
        ExternalRepoMountSpec: {
            /** Codified Profile Sha256 */
            codified_profile_sha256?: string | null;
            /**
             * Constraints Hint
             * @default
             */
            constraints_hint: string;
            /** Display Name */
            display_name: string;
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /** Eval Entrypoint */
            eval_entrypoint?: string[] | null;
            /** Eval Script Sha256 */
            eval_script_sha256?: string | null;
            /** Export Entrypoint */
            export_entrypoint?: string[] | null;
            /**
             * Export Output Subdir
             * @default exported_model
             */
            export_output_subdir: string;
            /**
             * Git Ref
             * @default main
             */
            git_ref: string;
            /** Github Url */
            github_url?: string | null;
            input_contract?: components["schemas"]["ExternalInputContract"];
            /**
             * Learning Paradigms
             * @default [
             *       "supervised"
             *     ]
             */
            learning_paradigms: string[];
            /**
             * License Spdx
             * @default Apache-2.0
             */
            license_spdx: string;
            /** Local Path */
            local_path: string;
            metrics_mapping?: components["schemas"]["ExternalMetricsMapping"];
            /**
             * Metrics Output Path
             * @default metrics.json
             */
            metrics_output_path: string;
            /**
             * Model Family
             * @default custom
             */
            model_family: string;
            /** Mutable Axes */
            mutable_axes: components["schemas"]["AxisSpec"][];
            output_parser?: components["schemas"]["ExternalOutputParserSpec"];
            /**
             * Pipeline Status
             * @default draft
             * @enum {string}
             */
            pipeline_status: "draft" | "analyzed" | "codified_locked";
            /** Repo Id */
            repo_id: string;
            resource_constraints?: components["schemas"]["ExternalResourceConstraints"];
            /** Sealed Holdout Entrypoint */
            sealed_holdout_entrypoint?: string[] | null;
            /** Shared Cache Subdirs */
            shared_cache_subdirs?: {
                [key: string]: string;
            };
            /** Smoke Entrypoint */
            smoke_entrypoint?: string[] | null;
            /** Smoke Timeout Sec */
            smoke_timeout_sec?: number | null;
            track_id: components["schemas"]["TrackId"];
            /** Train Entrypoint */
            train_entrypoint: string[];
            /** Train Timeout Sec */
            train_timeout_sec?: number | null;
            /**
             * Training Modes
             * @default [
             *       "full_ft",
             *       "peft_lora"
             *     ]
             */
            training_modes: string[];
        };
        /**
         * ExternalRepoOnboardingPlan
         * @description Schema-verified Part 1 analysis plan routing a repo into Track A or Track B.
         */
        ExternalRepoOnboardingPlan: {
            /** Analysis Rationale */
            analysis_rationale: string;
            /** Detected Framework */
            detected_framework: string;
            /** License Spdx */
            license_spdx: string;
            /** Model Family */
            model_family: string;
            recommended_track: components["schemas"]["TrackId"];
            suggested_spec: components["schemas"]["ExternalRepoMountSpec"];
            /**
             * Verification Checklist
             * @default []
             */
            verification_checklist: string[];
        };
        /**
         * ExternalRepoRunRequest
         * @description Request to execute bounded generational training rounds on an external repo.
         */
        ExternalRepoRunRequest: {
            /** Cli Agent */
            cli_agent?: string | null;
            /**
             * Confirm Live
             * @default false
             */
            confirm_live: boolean;
            /**
             * Mock
             * @default true
             */
            mock: boolean;
            /**
             * Mock Delay Ms
             * @default 0
             */
            mock_delay_ms: number;
            /** Model */
            model?: string | null;
            /** Provider */
            provider?: ("mock" | "openai" | "anthropic" | "local_cli") | null;
            /**
             * Rounds
             * @default 1
             */
            rounds: number;
            /**
             * Run Budget Usd
             * @default 0
             */
            run_budget_usd: number;
            /**
             * Stop On Target
             * @default true
             */
            stop_on_target: boolean;
            /**
             * User Prompt
             * @default
             */
            user_prompt: string;
        };
        /**
         * ExternalRepoStatusItem
         * @description Registered external GitHub training repository plus live mount validation status.
         */
        ExternalRepoStatusItem: {
            /**
             * Is Builtin
             * @default false
             */
            is_builtin: boolean;
            /**
             * Issues
             * @default []
             */
            issues: string[];
            /** Mounted */
            mounted: boolean;
            spec: components["schemas"]["ExternalRepoMountSpec"];
            /** Valid */
            valid: boolean;
        };
        /**
         * ExternalRepoValidateRequest
         * @description Request to validate or register an external training repo mount spec.
         */
        ExternalRepoValidateRequest: {
            spec: components["schemas"]["ExternalRepoMountSpec"];
            /**
             * Unlock Codified
             * @default false
             */
            unlock_codified: boolean;
        };
        /**
         * ExternalRepoValidateResponse
         * @description Result of validating an external training repo mount specification.
         */
        ExternalRepoValidateResponse: {
            /**
             * Issues
             * @default []
             */
            issues: string[];
            /** Mounted */
            mounted: boolean;
            /** Repo Id */
            repo_id: string;
            /** Valid */
            valid: boolean;
        };
        /**
         * ExternalResourceConstraints
         * @description Hard local compute/memory/quality constraints participating in promotion gates.
         */
        ExternalResourceConstraints: {
            /**
             * Confirm Seeds
             * @default []
             */
            confirm_seeds: number[];
            /** Max Hallucination Rate */
            max_hallucination_rate?: number | null;
            /**
             * Max Oom Retries
             * @default 2
             */
            max_oom_retries: number;
            /** Max Train Time Sec */
            max_train_time_sec?: number | null;
            /** Max Vram Mb */
            max_vram_mb?: number | null;
            /** Min Effective Fps */
            min_effective_fps?: number | null;
            /** Min Format Compliance Rate */
            min_format_compliance_rate?: number | null;
            /** Min General Retention Score */
            min_general_retention_score?: number | null;
            /**
             * Min Promotion Delta
             * @default 0
             */
            min_promotion_delta: number;
            /** Target Primary Score */
            target_primary_score?: number | null;
        };
        /**
         * ExternalTrainingMetrics
         * @description Standardized objective training/evaluation metrics from an external repo.
         */
        ExternalTrainingMetrics: {
            /** Aux Metrics */
            aux_metrics?: {
                [key: string]: number;
            };
            /** Concept Presence Acc */
            concept_presence_acc?: number | null;
            /** Dice */
            dice?: number | null;
            /**
             * Effective Fps
             * @default 0
             */
            effective_fps: number;
            /**
             * Elapsed Sec
             * @default 0
             */
            elapsed_sec: number;
            /** Error Buckets */
            error_buckets?: {
                [key: string]: number;
            };
            /** Format Compliance Rate */
            format_compliance_rate?: number | null;
            /** General Retention Score */
            general_retention_score?: number | null;
            /** Hallucination Rate */
            hallucination_rate?: number | null;
            /** Map 50 */
            map_50?: number | null;
            /** Map 50 95 */
            map_50_95?: number | null;
            /** Miou */
            miou?: number | null;
            /**
             * Peak Vram Mb
             * @default 0
             */
            peak_vram_mb: number;
            /** Primary Score */
            primary_score: number;
            /** Retrieval Recall At K */
            retrieval_recall_at_k?: number | null;
            /** Top1 Accuracy */
            top1_accuracy?: number | null;
            /** Top5 Accuracy */
            top5_accuracy?: number | null;
            /** Train Loss */
            train_loss?: number | null;
            /** Val Loss */
            val_loss?: number | null;
            /** Visual Grounding Acc */
            visual_grounding_acc?: number | null;
        };
        /**
         * FsmStateRecord
         * @description Persisted M18 fsm_state table representation for one track.
         */
        FsmStateRecord: {
            /** Ab Benchmark Id */
            ab_benchmark_id?: string | null;
            /** Active Harness Commit */
            active_harness_commit: string;
            /** Anchor Code Commit */
            anchor_code_commit?: string | null;
            /**
             * Anchor Frontier
             * @default 0
             */
            anchor_frontier: number;
            /** Base Harness Commit */
            base_harness_commit?: string | null;
            /** Benchmark Axis Cursors */
            benchmark_axis_cursors?: {
                [key: string]: number;
            };
            /** Cand Harness Commit */
            cand_harness_commit?: string | null;
            /**
             * Consecutive Rollbacks
             * @default 0
             */
            consecutive_rollbacks: number;
            /**
             * Cooldown Remaining
             * @default 0
             */
            cooldown_remaining: number;
            /** Pending Revision Id */
            pending_revision_id?: number | null;
            /**
             * Status
             * @default IDLE
             * @enum {string}
             */
            status: "IDLE" | "PENDING_AB_EVAL" | "COOLDOWN";
            track_id: components["schemas"]["TrackId"];
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /**
         * HealthResponse
         * @description Public gateway liveness and non-secret runtime posture summary.
         */
        HealthResponse: {
            /** Auth Enabled */
            auth_enabled: boolean;
            /** Docs Enabled */
            docs_enabled: boolean;
            /**
             * Runtime Profile
             * @enum {string}
             */
            runtime_profile: "ci_mock" | "live_gpu";
            /**
             * Sandbox Mode
             * @enum {string}
             */
            sandbox_mode: "subprocess_pgroup" | "docker";
            /**
             * Status
             * @enum {string}
             */
            status: "ok" | "degraded";
            /** Timestamp Utc */
            timestamp_utc: string;
            /** Version */
            version: string;
            /**
             * Web Only Operations
             * @default true
             */
            web_only_operations: boolean;
        };
        /**
         * JobCreateResponse
         * @description HTTP 202 acknowledgement returned when an async background job is enqueued.
         */
        JobCreateResponse: {
            /** Benchmark Id */
            benchmark_id?: string | null;
            /** Created Utc */
            created_utc: string;
            /** Job Id */
            job_id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "knowledge_ingest" | "track_baseline" | "track_run" | "external_repo_run";
            /**
             * Status
             * @enum {string}
             */
            status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
            track_id?: components["schemas"]["TrackId"] | null;
        };
        /**
         * JobRecord
         * @description Persisted background job state stored in SQLite WAL.
         */
        JobRecord: {
            /** Benchmark Id */
            benchmark_id?: string | null;
            /**
             * Cancel Requested
             * @default false
             */
            cancel_requested: boolean;
            /** Created Utc */
            created_utc: string;
            error?: components["schemas"]["ApiErrorDetail"] | null;
            /** Finished Utc */
            finished_utc?: string | null;
            /** Job Id */
            job_id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "knowledge_ingest" | "track_baseline" | "track_run" | "external_repo_run";
            /**
             * Progress
             * @default 0
             */
            progress: number;
            /**
             * Progress Message
             * @default
             */
            progress_message: string;
            /** Request Payload */
            request_payload?: {
                [key: string]: unknown;
            };
            /** Result Payload */
            result_payload?: {
                [key: string]: unknown;
            } | null;
            /** Started Utc */
            started_utc?: string | null;
            /**
             * Status
             * @enum {string}
             */
            status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
            track_id?: components["schemas"]["TrackId"] | null;
        };
        /**
         * KnowledgeIngestRequest
         * @description Request to parse, temporally sanitize (M6), and FTS5-index (M7) seed lineages.
         */
        KnowledgeIngestRequest: {
            /** Cutoff Date */
            cutoff_date?: string | null;
            /**
             * Drop Post Cutoff
             * @default false
             */
            drop_post_cutoff: boolean;
            /**
             * Mock Delay Ms
             * @default 0
             */
            mock_delay_ms: number;
            /** Seed Dir */
            seed_dir?: string | null;
            /**
             * Seed Files
             * @default []
             */
            seed_files: string[];
        };
        /**
         * KnowledgeSearchResponse
         * @description FTS5 strategy search results from M7 KnowledgeRetriever.
         */
        KnowledgeSearchResponse: {
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Query */
            query: string;
            /** Total */
            total: number;
            track_id?: components["schemas"]["TrackId"] | null;
            /**
             * Triplets
             * @default []
             */
            triplets: components["schemas"]["EvolutionDiffTriplet"][];
        };
        /**
         * KnowledgeStatsResponse
         * @description Read-only summary of indexed SQLite FTS5 knowledge base.
         */
        KnowledgeStatsResponse: {
            /** Db Exists */
            db_exists: boolean;
            /** Latest Published Date */
            latest_published_date?: string | null;
            /** Total Triplets */
            total_triplets: number;
            /** Triplets By Track */
            triplets_by_track?: {
                [key: string]: number;
            };
        };
        /**
         * ManifestVerifyRequest
         * @description Request to verify eval_readonly/integrity_manifest.sha256.
         */
        ManifestVerifyRequest: {
            /**
             * Check Only
             * @default true
             */
            check_only: boolean;
        };
        /**
         * ManifestVerifyResponse
         * @description Result of M16 verify_eval_manifest integrity verification.
         */
        ManifestVerifyResponse: {
            /** Anchor Sha256 */
            anchor_sha256?: string | null;
            /** Error Message */
            error_message?: string | null;
            /** Manifest Path */
            manifest_path: string;
            /** Verified */
            verified: boolean;
        };
        /**
         * MetaEvaluateRequest
         * @description Request to adjudicate a pending paired A/B harness revision via OLS.
         */
        MetaEvaluateRequest: {
            /** Benchmark Id */
            benchmark_id: string;
            track_id: components["schemas"]["TrackId"];
        };
        /**
         * MetaHarnessResponse
         * @description Pinned read-only harness files loaded from M2 HarnessRegistry.
         */
        MetaHarnessResponse: {
            /** Files */
            files: {
                [key: string]: string;
            };
            /** Output Json Schema */
            output_json_schema?: {
                [key: string]: unknown;
            };
            /**
             * Output Schema Name
             * @default EvolutionHypothesis
             */
            output_schema_name: string;
            /** Ref */
            ref: string;
            /**
             * Skills
             * @default []
             */
            skills: string[];
            track_id: components["schemas"]["TrackId"];
        };
        /**
         * MetaProposeRequest
         * @description Request to propose an outer harness revision (enters PENDING_AB_EVAL).
         */
        MetaProposeRequest: {
            /** Benchmark Id */
            benchmark_id: string;
            /** File Updates */
            file_updates: {
                [key: string]: string;
            };
            /** Rationale */
            rationale: string;
            track_id: components["schemas"]["TrackId"];
        };
        /**
         * MetaProposeResponse
         * @description Created candidate harness revision metadata and updated FSM state.
         */
        MetaProposeResponse: {
            /** Benchmark Id */
            benchmark_id: string;
            fsm_state: components["schemas"]["FsmStateRecord"];
            /** Revision Id */
            revision_id: number;
            track_id: components["schemas"]["TrackId"];
        };
        /**
         * MetaRevisionDecision
         * @description Zero-intercept OLS A/B adjudication outcome produced by M3 MetaEvolver.
         */
        MetaRevisionDecision: {
            /** Benchmark Id */
            benchmark_id: string;
            /** Best Frontier Commit */
            best_frontier_commit?: string | null;
            /** Common Prefix N */
            common_prefix_n: number;
            /** Consecutive Rollbacks */
            consecutive_rollbacks: number;
            /** Cooldown Remaining */
            cooldown_remaining: number;
            /**
             * Decision
             * @enum {string}
             */
            decision: "INSUFFICIENT_TRIALS" | "ACCEPT_MERGE" | "REJECT_FLAT" | "ROLLBACK_REGRESSION";
            /** Delta K */
            delta_k: number;
            /** K Base */
            k_base: number;
            /** K Cand */
            k_cand: number;
            /** New Active Harness Commit */
            new_active_harness_commit: string;
            /**
             * New Status
             * @enum {string}
             */
            new_status: "IDLE" | "PENDING_AB_EVAL" | "COOLDOWN";
            /** R Valid */
            r_valid: number;
            /** Revision Id */
            revision_id: number;
            track_id: components["schemas"]["TrackId"];
        };
        /**
         * MetaRevisionRecord
         * @description Persisted row representation from M18 meta_revisions table.
         */
        MetaRevisionRecord: {
            /** Benchmark Id */
            benchmark_id: string;
            /** Best Frontier Commit */
            best_frontier_commit?: string | null;
            /** Common Prefix N */
            common_prefix_n: number;
            /** Consecutive Rollbacks */
            consecutive_rollbacks: number;
            /** Cooldown Remaining */
            cooldown_remaining: number;
            /** Created Utc */
            created_utc: string;
            /**
             * Decision
             * @enum {string}
             */
            decision: "INSUFFICIENT_TRIALS" | "ACCEPT_MERGE" | "REJECT_FLAT" | "ROLLBACK_REGRESSION";
            /** Delta K */
            delta_k: number;
            /** K Base */
            k_base: number;
            /** K Cand */
            k_cand: number;
            /** New Active Harness Commit */
            new_active_harness_commit: string;
            /**
             * New Status
             * @enum {string}
             */
            new_status: "IDLE" | "PENDING_AB_EVAL" | "COOLDOWN";
            /** R Valid */
            r_valid: number;
            /** Revision Id */
            revision_id: number;
            track_id: components["schemas"]["TrackId"];
        };
        /**
         * MetaStateResponse
         * @description Current M3/M18 FSM state keyed by TrackId.
         */
        MetaStateResponse: {
            /**
             * Outer Coordinator Frozen
             * @default true
             */
            outer_coordinator_frozen: boolean;
            /** States */
            states: {
                [key: string]: components["schemas"]["FsmStateRecord"];
            };
        };
        /**
         * ModelPricing
         * @description Per-model token pricing (USD per 1M tokens) and billing mode.
         */
        ModelPricing: {
            /**
             * Billing Mode
             * @default metered_api
             * @enum {string}
             */
            billing_mode: "metered_api" | "subscription_local_cli";
            /**
             * Cache Read Usd Per 1M Tokens
             * @default 0
             */
            cache_read_usd_per_1m_tokens: number;
            /**
             * Cache Write Usd Per 1M Tokens
             * @default 0
             */
            cache_write_usd_per_1m_tokens: number;
            /** Input Usd Per 1M Tokens */
            input_usd_per_1m_tokens: number;
            /** Output Usd Per 1M Tokens */
            output_usd_per_1m_tokens: number;
            /**
             * Provider
             * @enum {string}
             */
            provider: "openai" | "anthropic" | "mock" | "local_cli";
        };
        /** PaginatedResponse[BaselineRecord] */
        PaginatedResponse_BaselineRecord_: {
            /**
             * Items
             * @default []
             */
            items: components["schemas"]["BaselineRecord"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** PaginatedResponse[ExperimentRecord] */
        PaginatedResponse_ExperimentRecord_: {
            /**
             * Items
             * @default []
             */
            items: components["schemas"]["ExperimentRecord"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** PaginatedResponse[JobRecord] */
        PaginatedResponse_JobRecord_: {
            /**
             * Items
             * @default []
             */
            items: components["schemas"]["JobRecord"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** PaginatedResponse[MetaRevisionRecord] */
        PaginatedResponse_MetaRevisionRecord_: {
            /**
             * Items
             * @default []
             */
            items: components["schemas"]["MetaRevisionRecord"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /**
         * ParetoDashboardResponse
         * @description Structured Pareto groups plus M18 SSOT Markdown dashboard text.
         */
        ParetoDashboardResponse: {
            /**
             * Groups
             * @default []
             */
            groups: components["schemas"]["ParetoFrontierGroup"][];
            /** Markdown */
            markdown: string;
        };
        /**
         * ParetoFrontierGroup
         * @description Pareto non-dominated experiment set for a single (track_id, benchmark_id) pair.
         */
        ParetoFrontierGroup: {
            /** Benchmark Id */
            benchmark_id: string;
            /**
             * Frontier Experiments
             * @default []
             */
            frontier_experiments: components["schemas"]["ExperimentRecord"][];
            /** Total Experiments */
            total_experiments: number;
            track_id: components["schemas"]["TrackId"];
            /** Valid Experiments */
            valid_experiments: number;
        };
        /**
         * RuntimeEnvStatusResponse
         * @description Boolean-only credential and runtime environment status (never exposes raw secrets).
         */
        RuntimeEnvStatusResponse: {
            /** Anthropic Api Key Configured */
            anthropic_api_key_configured: boolean;
            /** Api Base Url Configured */
            api_base_url_configured: boolean;
            /** Api Token Configured */
            api_token_configured: boolean;
            /**
             * Gpu Available
             * @default false
             */
            gpu_available: boolean;
            /** Local Cli Agent */
            local_cli_agent: string;
            /** Local Cli Agent Available */
            local_cli_agent_available?: {
                [key: string]: boolean;
            };
            /** Openai Api Key Configured */
            openai_api_key_configured: boolean;
            /** Provider */
            provider: string;
            /**
             * Runtime Profile
             * @enum {string}
             */
            runtime_profile: "ci_mock" | "live_gpu";
            /**
             * Sandbox Mode
             * @enum {string}
             */
            sandbox_mode: "subprocess_pgroup" | "docker";
            /**
             * Webui Bundled
             * @default false
             */
            webui_bundled: boolean;
        };
        /**
         * SystemConfigSummaryResponse
         * @description Redacted effective system, benchmark, and pricing configuration summary.
         */
        SystemConfigSummaryResponse: {
            /** Available Models */
            available_models: {
                [key: string]: components["schemas"]["ModelPricing"];
            };
            /** Benchmarks */
            benchmarks: {
                [key: string]: components["schemas"]["BenchmarkSpec"];
            };
            /** Cooldown Cycles */
            cooldown_cycles: number;
            /** Daily Budget Usd */
            daily_budget_usd: number;
            /** Eval Manifest Anchor Sha256 */
            eval_manifest_anchor_sha256?: string | null;
            /** Eval Manifest Path */
            eval_manifest_path: string;
            /** Eval Seeds */
            eval_seeds: number[];
            /** Fixed Val Subset */
            fixed_val_subset: boolean;
            /** Knowledge Cutoff Date */
            knowledge_cutoff_date: string;
            /**
             * Local Cli Agents
             * @default []
             */
            local_cli_agents: string[];
            /** Max Cli Calls Per Run */
            max_cli_calls_per_run?: number | null;
            /** Max Consecutive Rollbacks */
            max_consecutive_rollbacks: number;
            /** Min Trials */
            min_trials: number;
            /** Min Valid Rate Floor */
            min_valid_rate_floor: number;
            /**
             * Outer Coordinator Frozen
             * @default true
             */
            outer_coordinator_frozen: boolean;
            /** Run Budget Usd */
            run_budget_usd?: number | null;
            /**
             * Runtime Profile
             * @enum {string}
             */
            runtime_profile: "ci_mock" | "live_gpu";
            /**
             * Sandbox Mode
             * @enum {string}
             */
            sandbox_mode: "subprocess_pgroup" | "docker";
            /** Slope Epsilon */
            slope_epsilon: number;
            /** Tracks */
            tracks: {
                [key: string]: components["schemas"]["TrackSpec"];
            };
            /**
             * Web Only Operations
             * @default true
             */
            web_only_operations: boolean;
        };
        /**
         * TrackAxisFileResponse
         * @description White-box source snapshot for a registered evolvable axis target file.
         */
        TrackAxisFileResponse: {
            /** Axis Id */
            axis_id: string;
            /** Content */
            content: string;
            /** Evolve Block Content */
            evolve_block_content?: string | null;
            /** Evolve End Line */
            evolve_end_line?: number | null;
            /** Evolve Start Line */
            evolve_start_line?: number | null;
            /** File Path */
            file_path: string;
            /** Source Ref */
            source_ref: string;
            track_id: components["schemas"]["TrackId"];
        };
        /**
         * TrackBaselineRequest
         * @description Request to execute frozen baseline runner via M16/M17/M18.
         */
        TrackBaselineRequest: {
            /** Benchmark Id */
            benchmark_id: string;
            /**
             * Confirm Live
             * @default false
             */
            confirm_live: boolean;
            /**
             * Mock
             * @default true
             */
            mock: boolean;
            /**
             * Mock Delay Ms
             * @default 0
             */
            mock_delay_ms: number;
            /**
             * Run Budget Usd
             * @default 0
             */
            run_budget_usd: number;
        };
        /**
         * TrackDetailResponse
         * @description Track registry metadata, alternating axis schedule, benchmarks, and FSM state.
         */
        TrackDetailResponse: {
            /**
             * Benchmarks
             * @default []
             */
            benchmarks: components["schemas"]["BenchmarkSpec"][];
            fsm_state: components["schemas"]["FsmStateRecord"];
            schedule: components["schemas"]["TrackScheduleConfig"];
            spec: components["schemas"]["TrackSpec"];
        };
        /**
         * TrackExportRequest
         * @description Request to directly export the converged frontier model artifacts (no optimization).
         */
        TrackExportRequest: {
            /** Benchmark Id */
            benchmark_id: string;
            /**
             * Export Format
             * @default native
             * @enum {string}
             */
            export_format: "native" | "onnx" | "safetensors" | "gguf";
            /** Output Subdir */
            output_subdir?: string | null;
        };
        /**
         * TrackExportResponse
         * @description Outcome of directly exporting converged built-in track artifacts.
         */
        TrackExportResponse: {
            /** Benchmark Id */
            benchmark_id: string;
            /** Commit Hash */
            commit_hash: string;
            /** Export Dir */
            export_dir: string;
            /**
             * Export Format
             * @enum {string}
             */
            export_format: "native" | "onnx" | "safetensors" | "gguf";
            /**
             * Exported Files
             * @default []
             */
            exported_files: string[];
            /** Manifest Sha256 */
            manifest_sha256: string;
            /**
             * Notes
             * @default
             */
            notes: string;
            /** Primary Score */
            primary_score?: number | null;
            track_id: components["schemas"]["TrackId"];
        };
        /**
         * TrackId
         * @description Canonical track identifiers for the dual-track architecture.
         * @enum {string}
         */
        TrackId: "track_a" | "track_b";
        /**
         * TrackListResponse
         * @description All registered tracks and their current FSM/schedule state.
         */
        TrackListResponse: {
            /**
             * Tracks
             * @default []
             */
            tracks: components["schemas"]["TrackDetailResponse"][];
        };
        /**
         * TrackRunRequest
         * @description Request to execute bounded RSI evolution rounds on a track and benchmark.
         */
        TrackRunRequest: {
            /** Benchmark Id */
            benchmark_id: string;
            /** Cli Agent */
            cli_agent?: string | null;
            /**
             * Confirm Live
             * @default false
             */
            confirm_live: boolean;
            /**
             * Island Id
             * @default island-0
             */
            island_id: string;
            /**
             * Mock
             * @default true
             */
            mock: boolean;
            /**
             * Mock Delay Ms
             * @default 0
             */
            mock_delay_ms: number;
            /** Model */
            model?: string | null;
            /** Provider */
            provider?: ("mock" | "openai" | "anthropic" | "local_cli") | null;
            /**
             * Rounds
             * @default 1
             */
            rounds: number;
            /**
             * Run Budget Usd
             * @default 0
             */
            run_budget_usd: number;
            /**
             * User Prompt
             * @default
             */
            user_prompt: string;
        };
        /**
         * TrackScheduleConfig
         * @description Alternating axis-freeze schedule for one track.
         */
        TrackScheduleConfig: {
            /** Axes */
            axes: components["schemas"]["AxisSpec"][];
            /**
             * Max Cycles Per Axis
             * @default 1
             */
            max_cycles_per_axis: number;
            track_id: components["schemas"]["TrackId"];
        };
        /**
         * TrackSpec
         * @description Declarative registry entry mapping track directories, modules, and schedule.
         */
        TrackSpec: {
            /** Baseline Runner Module */
            baseline_runner_module: string;
            /** Harness Dir */
            harness_dir: string;
            /** Judge Module */
            judge_module: string;
            /** Runner Module */
            runner_module: string;
            /** Schedule Path */
            schedule_path: string;
            /** Track Dir */
            track_dir: string;
            track_id: components["schemas"]["TrackId"];
        };
        /** ValidationError */
        ValidationError: {
            /** Context */
            ctx?: Record<string, never>;
            /** Input */
            input?: unknown;
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    get_config_summary_api_v1_config_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_SystemConfigSummaryResponse_"];
                };
            };
        };
    };
    get_env_status_api_v1_env_status_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_RuntimeEnvStatusResponse_"];
                };
            };
        };
    };
    list_external_repos_api_v1_external_repos_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_ExternalRepoListResponse_"];
                };
            };
        };
    };
    analyze_external_repo_api_v1_external_repos_analyze_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExternalRepoAnalyzeRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_ExternalRepoAnalyzeResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    register_external_repo_api_v1_external_repos_register_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExternalRepoValidateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_ExternalRepoStatusItem_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    validate_external_repo_api_v1_external_repos_validate_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExternalRepoValidateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_ExternalRepoValidateResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    codify_external_repo_api_v1_external_repos__repo_id__codify_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                repo_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExternalRepoCodifyRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_ExternalRepoCodifyResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_external_repo_api_v1_external_repos__repo_id__delete_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                repo_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_ExternalRepoDeleteResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    export_external_repo_api_v1_external_repos__repo_id__export_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                repo_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExternalRepoExportRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_ExternalRepoExportResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_external_repo_holdout_api_v1_external_repos__repo_id__holdout_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                repo_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExternalRepoHoldoutRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_ExternalRepoHoldoutResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_external_repo_api_v1_external_repos__repo_id__run_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                repo_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ExternalRepoRunRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_JobCreateResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_health_api_v1_health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_HealthResponse_"];
                };
            };
        };
    };
    list_jobs_api_v1_jobs_get: {
        parameters: {
            query?: {
                status?: ("queued" | "running" | "succeeded" | "failed" | "cancelled") | null;
                kind?: ("knowledge_ingest" | "track_baseline" | "track_run" | "external_repo_run") | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_PaginatedResponse_JobRecord__"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_job_api_v1_jobs__job_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_JobRecord_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_job_api_v1_jobs__job_id__cancel_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_JobRecord_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    stream_job_sse_api_v1_jobs__job_id__events_get: {
        parameters: {
            query?: {
                after_seq?: number | null;
                last_event_id?: number | null;
                ticket?: string | null;
            };
            header?: {
                "Last-Event-ID"?: string | null;
            };
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_stream_ticket_api_v1_jobs__job_id__stream_ticket_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_dict_str__object__"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    ingest_knowledge_api_v1_knowledge_ingest_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["KnowledgeIngestRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_JobCreateResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    search_knowledge_api_v1_knowledge_search_get: {
        parameters: {
            query?: {
                q?: string;
                track_id?: components["schemas"]["TrackId"] | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_KnowledgeSearchResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_knowledge_stats_api_v1_knowledge_stats_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_KnowledgeStatsResponse_"];
                };
            };
        };
    };
    list_baselines_api_v1_ledger_baselines_get: {
        parameters: {
            query?: {
                track_id?: components["schemas"]["TrackId"] | null;
                benchmark_id?: string | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_PaginatedResponse_BaselineRecord__"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_cost_summary_api_v1_ledger_costs_get: {
        parameters: {
            query?: {
                utc_date?: string | null;
                provider?: string | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_CostSummaryResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_experiments_api_v1_ledger_experiments_get: {
        parameters: {
            query?: {
                track_id?: components["schemas"]["TrackId"] | null;
                benchmark_id?: string | null;
                valid_only?: boolean;
                ab_arm?: ("none" | "base" | "cand") | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_PaginatedResponse_ExperimentRecord__"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_experiment_detail_api_v1_ledger_experiments__experiment_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                experiment_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_ExperimentDetailRecord_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_meta_revisions_api_v1_ledger_meta_revisions_get: {
        parameters: {
            query?: {
                track_id?: components["schemas"]["TrackId"] | null;
                benchmark_id?: string | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_PaginatedResponse_MetaRevisionRecord__"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_pareto_dashboard_api_v1_ledger_pareto_get: {
        parameters: {
            query?: {
                track_id?: components["schemas"]["TrackId"] | null;
                benchmark_id?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_ParetoDashboardResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    verify_manifest_api_v1_manifest_verify_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["ManifestVerifyRequest"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_ManifestVerifyResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    evaluate_meta_revision_api_v1_meta_evaluate_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MetaEvaluateRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_MetaRevisionDecision_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_meta_harness_api_v1_meta_harness__track_id__get: {
        parameters: {
            query?: {
                ref?: string;
            };
            header?: never;
            path: {
                track_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_MetaHarnessResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    propose_meta_revision_api_v1_meta_propose_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MetaProposeRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_MetaProposeResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_meta_state_api_v1_meta_state_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_MetaStateResponse_"];
                };
            };
        };
    };
    list_tracks_api_v1_tracks_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_TrackListResponse_"];
                };
            };
        };
    };
    get_track_detail_api_v1_tracks__track_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                track_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_TrackDetailResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_track_axis_file_api_v1_tracks__track_id__axis_file_get: {
        parameters: {
            query: {
                file_path: string;
                benchmark_id?: string | null;
            };
            header?: never;
            path: {
                track_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_TrackAxisFileResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_track_baseline_api_v1_tracks__track_id__baseline_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                track_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TrackBaselineRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_JobCreateResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    export_track_model_api_v1_tracks__track_id__export_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                track_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TrackExportRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_TrackExportResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    run_track_evolution_api_v1_tracks__track_id__run_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                track_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TrackRunRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApiResponse_JobCreateResponse_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
}
