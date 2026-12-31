import React, { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Code2,
  Download,
  Edit3,
  GitBranch,
  Play,
  PlusCircle,
  ShieldAlert,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import { clsx } from "clsx";
import { RsiApiClientError } from "../api/client";
import type {
  AxisSpec,
  ExternalInputContract,
  ExternalOutputParserSpec,
  ExternalRepoMountSpec,
  ExternalResourceConstraints,
  HardCaseFeedbackSummary,
  TrackId,
  TrackRunRequest,
} from "../api/types";
import { useAuth } from "../state/auth";
import { useLocale } from "../state/i18n";
import { useSse } from "../state/sseStore";
import type { AppRoute } from "../components/AppShell";
import {
  GenerationalComparisonPanel,
  extractGenerationalRows,
} from "../components/GenerationalComparisonPanel";
import { LiveDangerModal } from "../components/LiveDangerModal";
import { EmptyState, ErrorBanner, LoadingState, StatusBadge } from "../components/UiPrimitives";

const TRAINING_MODE_OPTIONS = ["full_ft", "peft_lora", "peft_qlora", "peft_adapter"] as const;
const LEARNING_PARADIGM_OPTIONS = [
  "supervised",
  "rlhf",
  "dpo",
  "grpo",
  "reinforcement",
  "unsupervised",
] as const;
const ALLOWED_LICENSES = [
  "Apache-2.0",
  "MIT",
  "BSD-3-Clause",
  "BSD-2-Clause",
  "ISC",
  "SAM-License",
] as const;
const DEFAULT_RESOURCE_CONSTRAINTS: ExternalResourceConstraints = {
  min_promotion_delta: 0,
  max_oom_retries: 2,
  confirm_seeds: [],
};
const DEFAULT_OUTPUT_PARSER: ExternalOutputParserSpec = {
  format: "json",
  source: "file",
  aggregation: "last",
  csv_delimiter: ",",
  regex_patterns: {},
};

export function splitCommandArgs(raw: string): string[] {
  const args: string[] = [];
  let current = "";
  let quote: "'" | '"' | null = null;
  let escaping = false;

  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i] ?? "";
    if (escaping) {
      current += ch;
      escaping = false;
      continue;
    }
    if (ch === "\\" && quote !== "'") {
      escaping = true;
      continue;
    }
    if (quote) {
      if (ch === quote) {
        quote = null;
      } else {
        current += ch;
      }
      continue;
    }
    if (ch === "'" || ch === '"') {
      quote = ch;
      continue;
    }
    if (/\s/.test(ch)) {
      if (current.length > 0) {
        args.push(current);
        current = "";
      }
      continue;
    }
    current += ch;
  }
  if (escaping) {
    current += "\\";
  }
  if (current.length > 0) {
    args.push(current);
  }
  return args;
}

function defaultAxesForTrack(trackId: TrackId): AxisSpec[] {
  if (trackId === "track_a") {
    return [
      {
        axis_id: "local_prompt_harness",
        mutable_files: ["prompts/system_prompt.md"],
        description: "Layer 1: Local prompt & harness",
      },
      {
        axis_id: "data_and_training",
        mutable_files: ["recipes/train_config.py"],
        description: "Layer 2: Data & training",
      },
      {
        axis_id: "model_arch_loss_optim",
        mutable_files: ["recipes/loss_and_optim.py"],
        description: "Layer 3: Arch, loss & optimizer",
      },
    ];
  }
  return [
    {
      axis_id: "data_and_training",
      mutable_files: ["data/augment.py"],
      description: "Layer 1 (no prompt): Vision data & training",
    },
    {
      axis_id: "model_arch_loss_optim",
      mutable_files: ["models/loss.py"],
      description: "Layer 2 (no prompt): Arch, loss & optimizer",
    },
  ];
}

export function TracksStudioPage({
  onNavigate,
}: {
  onNavigate: (route: AppRoute, options?: { jobId?: string }) => void;
}): React.JSX.Element {
  const { apiClient, isUnlocked } = useAuth();
  const { t } = useLocale();
  const { openJobStream } = useSse();
  const queryClient = useQueryClient();

  const [selectedTrack, setSelectedTrack] = useState<TrackId>("track_a");
  const [selectedBenchmark, setSelectedBenchmark] = useState<string>("");
  const [isMock, setIsMock] = useState<boolean>(true);
  const [liveConfirmed, setLiveConfirmed] = useState<boolean>(false);
  const [liveBudgetUsd, setLiveBudgetUsd] = useState<number>(1.0);
  const [isDangerModalOpen, setIsDangerModalOpen] = useState<boolean>(false);

  const [rounds, setRounds] = useState<number>(1);
  const [islandId, setIslandId] = useState<string>("island-0");
  const [provider, setProvider] = useState<NonNullable<TrackRunRequest["provider"]>>("local_cli");
  const [cliAgent, setCliAgent] = useState<string>("agy");
  const [selectedModel, setSelectedModel] = useState<string>("");
  const [userPrompt, setUserPrompt] = useState<string>("");
  const [mockDelayMs, setMockDelayMs] = useState<number>(0);
  const [exportResultMsg, setExportResultMsg] = useState<string>("");
  const [showDiagnostics, setShowDiagnostics] = useState<boolean>(false);
  const [inspectedFile, setInspectedFile] = useState<string | null>(null);

  const [extModalOpen, setExtModalOpen] = useState<boolean>(false);
  const [extEditingRepoId, setExtEditingRepoId] = useState<string | null>(null);
  const [extEditingBaseSpec, setExtEditingBaseSpec] = useState<ExternalRepoMountSpec | null>(null);
  const [extTrackId, setExtTrackId] = useState<TrackId>("track_a");
  const [extUnlockCodified, setExtUnlockCodified] = useState<boolean>(false);
  const [extModalError, setExtModalError] = useState<unknown>(null);
  const [extAxisFilesText, setExtAxisFilesText] = useState<string[]>([]);
  const [extRepoId, setExtRepoId] = useState<string>("");
  const [extDisplayName, setExtDisplayName] = useState<string>("");
  const [extModelFamily, setExtModelFamily] = useState<string>("custom");
  const [extGithubUrl, setExtGithubUrl] = useState<string>("");
  const [extLocalPath, setExtLocalPath] = useState<string>("workspace/mounted_repos/custom_repo");
  const [extGitRef, setExtGitRef] = useState<string>("main");
  const [extLicense, setExtLicense] = useState<string>("Apache-2.0");
  const [extEntrypoint, setExtEntrypoint] = useState<string>(
    "python train.py --metrics-out {metrics_path}"
  );
  const [extSmokeEntrypoint, setExtSmokeEntrypoint] = useState<string>("");
  const [extEvalEntrypoint, setExtEvalEntrypoint] = useState<string>("");
  const [extHoldoutEntrypoint, setExtHoldoutEntrypoint] = useState<string>("");
  const [extExportEntrypoint, setExtExportEntrypoint] = useState<string>("");
  const [extMaxVramMb, setExtMaxVramMb] = useState<string>("");
  const [extTargetScore, setExtTargetScore] = useState<string>("");
  const [extMinPromotionDelta, setExtMinPromotionDelta] = useState<string>("0");
  const [extMaxOomRetries, setExtMaxOomRetries] = useState<string>("2");
  const [extConfirmSeeds, setExtConfirmSeeds] = useState<string>("");
  const [extResourceConstraints, setExtResourceConstraints] =
    useState<ExternalResourceConstraints>(DEFAULT_RESOURCE_CONSTRAINTS);
  const [extMetricsPath, setExtMetricsPath] = useState<string>("metrics.json");
  const [extPrimaryKey, setExtPrimaryKey] = useState<string>("primary_score");
  const [extHigherBetter, setExtHigherBetter] = useState<boolean>(true);
  const [extInputContract, setExtInputContract] = useState<ExternalInputContract>({});
  const [extOutputParser, setExtOutputParser] =
    useState<ExternalOutputParserSpec>(DEFAULT_OUTPUT_PARSER);
  const [extTrainingModes, setExtTrainingModes] = useState<string[]>(["full_ft", "peft_lora"]);
  const [extParadigms, setExtParadigms] = useState<string[]>(["supervised"]);
  const [extAxes, setExtAxes] = useState<AxisSpec[]>(() => defaultAxesForTrack("track_a"));
  const [extModalValidation, setExtModalValidation] = useState<string>("");
  const [extValidationMsg, setExtValidationMsg] = useState<string>("");
  const [conflictInfo, setConflictInfo] = useState<{
    activeJobId: string;
    lockKey: string;
    message: string;
  } | null>(null);
  const [submitError, setSubmitError] = useState<unknown>(null);

  const configQuery = useQuery({
    queryKey: ["system", "config"],
    queryFn: () => apiClient.getConfig(),
    enabled: isUnlocked,
  });

  const envQuery = useQuery({
    queryKey: ["system", "env"],
    queryFn: () => apiClient.getEnvStatus(),
    enabled: isUnlocked,
    staleTime: 15_000,
  });

  const detailQuery = useQuery({
    queryKey: ["tracks", "detail", selectedTrack],
    queryFn: () => apiClient.getTrackDetail(selectedTrack),
    enabled: isUnlocked,
  });

  const paretoQuery = useQuery({
    queryKey: ["ledger", "pareto", selectedTrack],
    queryFn: () => apiClient.getParetoDashboard({ track_id: selectedTrack }),
    enabled: isUnlocked,
  });

  const externalReposQuery = useQuery({
    queryKey: ["external-repos", "list"],
    queryFn: () => apiClient.listExternalRepos(),
    enabled: isUnlocked,
  });

  const recentJobsQuery = useQuery({
    queryKey: ["jobs", "recent", "tracks"],
    queryFn: () => apiClient.listJobs({ limit: 20, offset: 0 }),
    enabled: isUnlocked,
  });

  const axisFileQuery = useQuery({
    queryKey: ["tracks", "axis-file", selectedTrack, inspectedFile, selectedBenchmark],
    queryFn: () =>
      apiClient.getTrackAxisFile(
        selectedTrack,
        inspectedFile ?? "",
        selectedBenchmark || undefined
      ),
    enabled: isUnlocked && Boolean(inspectedFile),
  });

  useEffect(() => {
    const benches = detailQuery.data?.benchmarks ?? [];
    if (benches.length > 0 && !benches.some((b) => b.benchmark_id === selectedBenchmark)) {
      setSelectedBenchmark(benches[0]?.benchmark_id ?? "");
    }
  }, [detailQuery.data, selectedBenchmark]);

  useEffect(() => {
    const agents = configQuery.data?.local_cli_agents ?? [];
    if (agents.length > 0 && !agents.includes(cliAgent)) {
      setCliAgent(agents[0] ?? "agy");
    }
  }, [configQuery.data, cliAgent]);

  function handleJobSuccess(jobId: string): void {
    setConflictInfo(null);
    setSubmitError(null);
    openJobStream(jobId, { expandDrawer: true });
    void queryClient.invalidateQueries({ queryKey: ["jobs"] });
  }

  function handleJobError(err: unknown): void {
    if (err instanceof RsiApiClientError && err.status === 409 && err.code === "JOB_CONFLICT") {
      setConflictInfo({
        activeJobId: String(err.details.active_job_id ?? ""),
        lockKey: String(err.details.lock_key ?? ""),
        message: err.message,
      });
      setSubmitError(null);
      return;
    }
    setConflictInfo(null);
    setSubmitError(err);
  }

  const baselineMutation = useMutation({
    mutationFn: () =>
      apiClient.runTrackBaseline(selectedTrack, {
        benchmark_id: selectedBenchmark,
        mock: isMock,
        confirm_live: !isMock && liveConfirmed,
        run_budget_usd: !isMock ? liveBudgetUsd : 0,
        mock_delay_ms: isMock ? mockDelayMs : 0,
      }),
    onSuccess: (res) => handleJobSuccess(res.job_id),
    onError: handleJobError,
  });

  const runMutation = useMutation({
    mutationFn: () =>
      apiClient.runTrackEvolution(selectedTrack, {
        benchmark_id: selectedBenchmark,
        rounds,
        island_id: islandId.trim() || "island-0",
        mock: isMock,
        provider: isMock ? "mock" : provider,
        cli_agent: !isMock && provider === "local_cli" ? cliAgent : null,
        model: !isMock && selectedModel ? selectedModel : null,
        confirm_live: !isMock && liveConfirmed,
        run_budget_usd: !isMock ? liveBudgetUsd : 0,
        mock_delay_ms: isMock ? mockDelayMs : 0,
        user_prompt: userPrompt.trim(),
      }),
    onSuccess: (res) => handleJobSuccess(res.job_id),
    onError: handleJobError,
  });

  const exportTrackMutation = useMutation({
    mutationFn: () =>
      apiClient.exportTrackModel(selectedTrack, {
        benchmark_id: selectedBenchmark,
        export_format: "native",
      }),
    onSuccess: (res) => {
      setSubmitError(null);
      setExportResultMsg(
        `Exported ${res.track_id}/${res.benchmark_id} (${res.exported_files.length} files) -> ${res.export_dir} (sha256=${res.manifest_sha256.slice(0, 12)})`
      );
    },
    onError: (err) => setSubmitError(err),
  });

  const exportExternalMutation = useMutation({
    mutationFn: (repoId: string) =>
      apiClient.exportExternalRepo(repoId, {
        export_format: "native",
        mock: isMock,
        confirm_live: !isMock && liveConfirmed,
      }),
    onSuccess: (res) => {
      setSubmitError(null);
      setExportResultMsg(
        `Exported ${res.repo_id} (${res.exported_files.length} files) -> ${res.export_dir} (sha256=${res.manifest_sha256.slice(0, 12)})`
      );
    },
    onError: (err) => setSubmitError(err),
  });

  const holdoutExternalMutation = useMutation({
    mutationFn: (repoId: string) =>
      apiClient.runExternalRepoHoldout(repoId, {
        mock: isMock,
        confirm_live: !isMock && liveConfirmed,
      }),
    onSuccess: (res) => {
      setSubmitError(null);
      const statusLabel = res.passed ? "PASSED" : `VETOED(${res.veto_reasons.join(",")})`;
      setExtValidationMsg(
        `Holdout ${res.repo_id}: ${statusLabel} · score=${res.metrics.primary_score.toFixed(4)} · ${res.report_path}`
      );
    },
    onError: (err) => setSubmitError(err),
  });

  const runExternalMutation = useMutation({
    mutationFn: (repoId: string) =>
      apiClient.runExternalRepo(repoId, {
        rounds,
        mock: isMock,
        provider: isMock ? "mock" : provider,
        cli_agent: !isMock && provider === "local_cli" ? cliAgent : null,
        model: !isMock && selectedModel ? selectedModel : null,
        confirm_live: !isMock && liveConfirmed,
        run_budget_usd: !isMock ? liveBudgetUsd : 0,
        mock_delay_ms: isMock ? mockDelayMs : 0,
        user_prompt: userPrompt.trim(),
        stop_on_target: true,
      }),
    onSuccess: (res) => handleJobSuccess(res.job_id),
    onError: handleJobError,
  });

  useEffect(() => {
    setInspectedFile(null);
  }, [selectedTrack]);

  useEffect(() => {
    if (!inspectedFile && !extModalOpen) {
      return;
    }
    function onKeyDown(e: KeyboardEvent): void {
      if (e.key === "Escape") {
        if (extModalOpen) {
          setExtModalOpen(false);
        } else {
          setInspectedFile(null);
        }
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [inspectedFile, extModalOpen]);

  function openCreateExternalModal(): void {
    const initialAxes = defaultAxesForTrack(selectedTrack);
    setExtEditingRepoId(null);
    setExtEditingBaseSpec(null);
    setExtTrackId(selectedTrack);
    setExtUnlockCodified(false);
    setExtModalError(null);
    setExtRepoId("");
    setExtDisplayName("");
    setExtModelFamily("custom");
    setExtGithubUrl("");
    setExtLocalPath("workspace/mounted_repos/custom_repo");
    setExtGitRef("main");
    setExtLicense("Apache-2.0");
    setExtEntrypoint("python train.py --metrics-out {metrics_path}");
    setExtSmokeEntrypoint("");
    setExtEvalEntrypoint("");
    setExtHoldoutEntrypoint("");
    setExtExportEntrypoint("");
    setExtMaxVramMb("");
    setExtTargetScore("");
    setExtMinPromotionDelta("0");
    setExtMaxOomRetries("2");
    setExtConfirmSeeds("");
    setExtResourceConstraints(DEFAULT_RESOURCE_CONSTRAINTS);
    setExtMetricsPath("metrics.json");
    setExtPrimaryKey("primary_score");
    setExtHigherBetter(true);
    setExtInputContract({});
    setExtOutputParser(DEFAULT_OUTPUT_PARSER);
    setExtTrainingModes(["full_ft", "peft_lora"]);
    setExtParadigms(["supervised"]);
    setExtAxes(initialAxes);
    setExtAxisFilesText(initialAxes.map((a) => a.mutable_files.join(", ")));
    setExtModalValidation("");
    setExtModalOpen(true);
  }

  function openEditExternalModal(spec: ExternalRepoMountSpec): void {
    const copiedAxes = spec.mutable_axes.map((a) => ({
      ...a,
      mutable_files: [...a.mutable_files],
    }));
    setExtEditingRepoId(spec.repo_id);
    setExtEditingBaseSpec(spec);
    setExtTrackId(spec.track_id);
    setExtUnlockCodified(false);
    setExtModalError(null);
    setExtRepoId(spec.repo_id);
    setExtDisplayName(spec.display_name);
    setExtModelFamily(spec.model_family);
    setExtGithubUrl(spec.github_url ?? "");
    setExtLocalPath(spec.local_path);
    setExtGitRef(spec.git_ref);
    setExtLicense(spec.license_spdx);
    setExtEntrypoint(spec.train_entrypoint.join(" "));
    setExtSmokeEntrypoint(spec.smoke_entrypoint ? spec.smoke_entrypoint.join(" ") : "");
    setExtEvalEntrypoint(spec.eval_entrypoint ? spec.eval_entrypoint.join(" ") : "");
    setExtHoldoutEntrypoint(
      spec.sealed_holdout_entrypoint ? spec.sealed_holdout_entrypoint.join(" ") : ""
    );
    setExtExportEntrypoint(spec.export_entrypoint ? spec.export_entrypoint.join(" ") : "");
    setExtMaxVramMb(
      spec.resource_constraints?.max_vram_mb != null
        ? String(spec.resource_constraints.max_vram_mb)
        : ""
    );
    setExtTargetScore(
      spec.resource_constraints?.target_primary_score != null
        ? String(spec.resource_constraints.target_primary_score)
        : ""
    );
    setExtMinPromotionDelta(
      spec.resource_constraints?.min_promotion_delta != null
        ? String(spec.resource_constraints.min_promotion_delta)
        : "0"
    );
    setExtMaxOomRetries(
      spec.resource_constraints?.max_oom_retries != null
        ? String(spec.resource_constraints.max_oom_retries)
        : "2"
    );
    setExtConfirmSeeds((spec.resource_constraints?.confirm_seeds ?? []).join(", "));
    setExtResourceConstraints(
      spec.resource_constraints
        ? { ...DEFAULT_RESOURCE_CONSTRAINTS, ...spec.resource_constraints }
        : DEFAULT_RESOURCE_CONSTRAINTS
    );
    setExtMetricsPath(spec.metrics_output_path);
    setExtPrimaryKey(spec.metrics_mapping?.primary_score_key ?? "primary_score");
    setExtHigherBetter(spec.metrics_mapping?.higher_is_better ?? true);
    setExtInputContract(spec.input_contract ? { ...spec.input_contract } : {});
    setExtOutputParser(
      spec.output_parser ? { ...spec.output_parser } : DEFAULT_OUTPUT_PARSER
    );
    setExtTrainingModes([...spec.training_modes]);
    setExtParadigms([...spec.learning_paradigms]);
    setExtAxes(copiedAxes);
    setExtAxisFilesText(copiedAxes.map((a) => a.mutable_files.join(", ")));
    setExtModalValidation("");
    setExtModalOpen(true);
  }

  function buildExternalSpec(): ExternalRepoMountSpec {
    const base = extEditingBaseSpec;
    const entrypointParts = splitCommandArgs(extEntrypoint.trim());
    const smokeParts = splitCommandArgs(extSmokeEntrypoint.trim());
    const evalParts = splitCommandArgs(extEvalEntrypoint.trim());
    const holdoutParts = splitCommandArgs(extHoldoutEntrypoint.trim());
    const exportParts = splitCommandArgs(extExportEntrypoint.trim());
    const parsedMaxVram = extMaxVramMb.trim() ? Number(extMaxVramMb.trim()) : null;
    const parsedTarget = extTargetScore.trim() ? Number(extTargetScore.trim()) : null;
    const parsedMinDelta = extMinPromotionDelta.trim() ? Number(extMinPromotionDelta.trim()) : 0;
    const trimmedOom = extMaxOomRetries.trim();
    const parsedOomRetries = /^\d+$/.test(trimmedOom) ? Number.parseInt(trimmedOom, 10) : 2;
    const parsedSeeds = extConfirmSeeds
      .split(",")
      .map((s) => s.trim())
      .filter((s) => /^\d+$/.test(s))
      .map((s) => Number.parseInt(s, 10))
      .slice(0, 5);
    const preservedMapping = base?.metrics_mapping
      ? { ...base.metrics_mapping }
      : {
          primary_score_key: "primary_score",
          train_loss_key: "train_loss",
          val_loss_key: "val_loss",
          effective_fps_key: "effective_fps",
          peak_vram_mb_key: "peak_vram_mb",
          error_buckets_key: "error_buckets",
          aux_metric_keys: [] as string[],
          higher_is_better: true,
        };
    return {
      ...(base ?? {}),
      repo_id: extRepoId.trim(),
      track_id: extTrackId,
      display_name: extDisplayName.trim(),
      model_family: extModelFamily.trim() || "custom",
      github_url: extGithubUrl.trim() || null,
      local_path: extLocalPath.trim(),
      git_ref: extGitRef.trim() || "main",
      license_spdx: extLicense,
      train_entrypoint:
        entrypointParts.length > 0
          ? entrypointParts
          : ["python", "train.py", "--metrics-out", "{metrics_path}"],
      smoke_entrypoint: smokeParts.length > 0 ? smokeParts : null,
      smoke_timeout_sec: base?.smoke_timeout_sec ?? null,
      eval_entrypoint: evalParts.length > 0 ? evalParts : null,
      sealed_holdout_entrypoint: holdoutParts.length > 0 ? holdoutParts : null,
      export_entrypoint: exportParts.length > 0 ? exportParts : null,
      export_output_subdir: base?.export_output_subdir ?? "exported_model",
      resource_constraints: {
        ...extResourceConstraints,
        max_vram_mb:
          parsedMaxVram !== null && Number.isFinite(parsedMaxVram) && parsedMaxVram > 0
            ? parsedMaxVram
            : null,
        target_primary_score:
          parsedTarget !== null && Number.isFinite(parsedTarget) ? parsedTarget : null,
        min_promotion_delta:
          Number.isFinite(parsedMinDelta) && parsedMinDelta >= 0 ? parsedMinDelta : 0,
        max_oom_retries:
          Number.isInteger(parsedOomRetries) && parsedOomRetries >= 0 && parsedOomRetries <= 5
            ? parsedOomRetries
            : 2,
        confirm_seeds: parsedSeeds,
      },
      metrics_output_path: extMetricsPath.trim() || "metrics.json",
      metrics_mapping: {
        ...preservedMapping,
        primary_score_key: extPrimaryKey.trim() || "primary_score",
        higher_is_better: extHigherBetter,
      },
      input_contract: extInputContract,
      output_parser: extOutputParser,
      mutable_axes: extAxes.map((ax, idx) => {
        const rawText = extAxisFilesText[idx];
        const parsedFiles = (rawText !== undefined ? rawText : ax.mutable_files.join(", "))
          .split(",")
          .map((f) => f.trim())
          .filter(Boolean);
        return {
          axis_id: ax.axis_id.trim(),
          mutable_files: parsedFiles,
          description: ax.description ?? "",
        };
      }),
      training_modes: extTrainingModes.length > 0 ? extTrainingModes : ["full_ft"],
      learning_paradigms: extParadigms.length > 0 ? extParadigms : ["supervised"],
      constraints_hint: base?.constraints_hint ?? "",
      pipeline_status: base?.pipeline_status ?? "draft",
      enabled: base?.enabled ?? true,
    };
  }

  const validateExternalMutation = useMutation({
    mutationFn: (vars: { spec: ExternalRepoMountSpec; unlockCodified: boolean }) =>
      apiClient.validateExternalRepo(vars.spec, { unlockCodified: vars.unlockCodified }),
    onSuccess: (res) => {
      setExtModalError(null);
      const msg = res.valid
        ? `${res.repo_id}: valid & mounted`
        : `${res.repo_id}: ${res.issues.join("; ") || "not mounted"}`;
      setExtValidationMsg(msg);
      if (extModalOpen) {
        setExtModalValidation(msg);
      }
    },
    onError: (err) => {
      if (extModalOpen) {
        setExtModalError(err);
      } else {
        setSubmitError(err);
      }
    },
  });

  const registerExternalMutation = useMutation({
    mutationFn: (vars: { spec: ExternalRepoMountSpec; unlockCodified: boolean }) =>
      apiClient.registerExternalRepo(vars.spec, { unlockCodified: vars.unlockCodified }),
    onSuccess: (item) => {
      setExtModalOpen(false);
      setExtEditingRepoId(null);
      setExtEditingBaseSpec(null);
      setExtUnlockCodified(false);
      setExtModalError(null);
      setExtRepoId("");
      setExtDisplayName("");
      setExtGithubUrl("");
      setExtModalValidation("");
      setExtValidationMsg(
        item.valid
          ? `${item.spec.repo_id}: registered & ready`
          : `${item.spec.repo_id}: registered (${item.issues.join("; ") || "pending local clone"})`
      );
      void queryClient.invalidateQueries({ queryKey: ["external-repos"] });
    },
    onError: (err) => setExtModalError(err),
  });

  const deleteExternalMutation = useMutation({
    mutationFn: (repoId: string) => apiClient.deleteExternalRepo(repoId),
    onSuccess: (res) => {
      setExtValidationMsg(
        res.restored_builtin
          ? `${res.repo_id}: reverted to built-in template`
          : `${res.repo_id}: removed from registry`
      );
      void queryClient.invalidateQueries({ queryKey: ["external-repos"] });
    },
    onError: (err) => setSubmitError(err),
  });

  const analyzeExternalMutation = useMutation({
    mutationFn: () =>
      apiClient.analyzeExternalRepo({
        local_path: extLocalPath.trim(),
        github_url: extGithubUrl.trim() || null,
        repo_id: (extEditingRepoId ?? extRepoId.trim()) || null,
        mock: isMock,
        confirm_live: !isMock && liveConfirmed,
        run_budget_usd: !isMock ? liveBudgetUsd : 0,
        user_prompt: userPrompt.trim(),
      }),
    onSuccess: (res) => {
      const s = res.plan.suggested_spec;
      const suggestedAxes = s.mutable_axes.map((ax) => ({
        axis_id: ax.axis_id,
        mutable_files: [...ax.mutable_files],
        description: ax.description ?? "",
      }));
      const preservedStatus =
        extEditingRepoId && extEditingBaseSpec?.pipeline_status
          ? extEditingBaseSpec.pipeline_status
          : s.pipeline_status;
      const preservedSha =
        extEditingRepoId && extEditingBaseSpec?.codified_profile_sha256
          ? extEditingBaseSpec.codified_profile_sha256
          : s.codified_profile_sha256;
      const mergedBaseSpec: ExternalRepoMountSpec = {
        ...s,
        repo_id: extEditingRepoId ?? s.repo_id,
        pipeline_status: preservedStatus,
        codified_profile_sha256: preservedSha,
      };
      const mergedConstraints: ExternalResourceConstraints = s.resource_constraints
        ? { ...DEFAULT_RESOURCE_CONSTRAINTS, ...s.resource_constraints }
        : DEFAULT_RESOURCE_CONSTRAINTS;

      setExtModalError(null);
      setExtEditingBaseSpec(mergedBaseSpec);
      setExtTrackId(s.track_id);
      if (!extEditingRepoId) {
        setExtRepoId(s.repo_id);
      }
      setExtDisplayName(s.display_name);
      setExtModelFamily(s.model_family);
      setExtGitRef(s.git_ref);
      setExtLicense(s.license_spdx);
      setExtEntrypoint(s.train_entrypoint.join(" "));
      setExtSmokeEntrypoint(s.smoke_entrypoint ? s.smoke_entrypoint.join(" ") : "");
      setExtEvalEntrypoint(s.eval_entrypoint ? s.eval_entrypoint.join(" ") : "");
      setExtHoldoutEntrypoint(
        s.sealed_holdout_entrypoint ? s.sealed_holdout_entrypoint.join(" ") : ""
      );
      setExtExportEntrypoint(s.export_entrypoint ? s.export_entrypoint.join(" ") : "");
      setExtMaxVramMb(
        mergedConstraints.max_vram_mb != null ? String(mergedConstraints.max_vram_mb) : ""
      );
      setExtTargetScore(
        mergedConstraints.target_primary_score != null
          ? String(mergedConstraints.target_primary_score)
          : ""
      );
      setExtMinPromotionDelta(
        mergedConstraints.min_promotion_delta != null
          ? String(mergedConstraints.min_promotion_delta)
          : "0"
      );
      setExtMaxOomRetries(
        mergedConstraints.max_oom_retries != null ? String(mergedConstraints.max_oom_retries) : "2"
      );
      setExtConfirmSeeds((mergedConstraints.confirm_seeds ?? []).join(", "));
      setExtResourceConstraints(mergedConstraints);
      setExtMetricsPath(s.metrics_output_path);
      setExtPrimaryKey(s.metrics_mapping?.primary_score_key ?? "primary_score");
      setExtHigherBetter(s.metrics_mapping?.higher_is_better ?? true);
      setExtInputContract(s.input_contract ? { ...s.input_contract } : {});
      setExtOutputParser(s.output_parser ? { ...s.output_parser } : DEFAULT_OUTPUT_PARSER);
      setExtAxes(suggestedAxes);
      setExtAxisFilesText(suggestedAxes.map((ax) => ax.mutable_files.join(", ")));
      setExtTrainingModes([...s.training_modes]);
      setExtParadigms([...s.learning_paradigms]);
      setExtModalValidation(
        `Analyzed -> ${res.plan.recommended_track.toUpperCase()} (${s.mutable_axes.length} layers, ${res.plan.detected_framework}, parser=${s.output_parser?.format ?? "json"}): ${res.plan.analysis_rationale}`
      );
    },
    onError: (err) => setExtModalError(err),
  });

  const codifyExternalMutation = useMutation({
    mutationFn: (repoId: string) =>
      apiClient.codifyExternalRepo(repoId, {
        scaffold_missing_recipes: true,
        force_recodify: false,
      }),
    onSuccess: (res) => {
      setExtValidationMsg(
        `${res.repo_id}: codified_locked (sha256=${res.codified_profile_sha256.slice(0, 12)}` +
          `${res.created_files.length > 0 ? `, scaffolded ${res.created_files.length} file(s)` : ""})`
      );
      void queryClient.invalidateQueries({ queryKey: ["external-repos"] });
    },
    onError: (err) => setSubmitError(err),
  });

  const latestComparison = useMemo(() => {
    const items = recentJobsQuery.data?.items ?? [];
    const repoList = externalReposQuery.data?.repos ?? [];
    const candidates: Array<{
      job: (typeof items)[number];
      rows: ReturnType<typeof extractGenerationalRows>;
      higherIsBetter: boolean;
    }> = [];
    for (const job of items) {
      if (
        job.status === "succeeded" &&
        job.track_id === selectedTrack &&
        (job.kind === "track_run" || job.kind === "external_repo_run")
      ) {
        const rows = extractGenerationalRows(job.kind, job.result_payload);
        if (rows.length > 0) {
          let higherIsBetter = true;
          if (typeof job.result_payload?.higher_is_better === "boolean") {
            higherIsBetter = job.result_payload.higher_is_better;
          } else if (job.kind === "external_repo_run") {
            const repoId =
              typeof job.result_payload?.repo_id === "string"
                ? job.result_payload.repo_id
                : typeof job.request_payload?.repo_id === "string"
                  ? job.request_payload.repo_id
                  : null;
            const matched = repoId ? repoList.find((r) => r.spec.repo_id === repoId) : undefined;
            if (matched && typeof matched.spec.metrics_mapping?.higher_is_better === "boolean") {
              higherIsBetter = matched.spec.metrics_mapping.higher_is_better;
            }
          }
          candidates.push({ job, rows, higherIsBetter });
        }
      }
    }
    if (candidates.length === 0) {
      return null;
    }
    if (selectedBenchmark) {
      const benchMatch = candidates.find(
        (c) => c.job.kind === "track_run" && c.job.benchmark_id === selectedBenchmark
      );
      if (benchMatch) {
        return benchMatch;
      }
    }
    return candidates[0] ?? null;
  }, [recentJobsQuery.data?.items, externalReposQuery.data?.repos, selectedTrack, selectedBenchmark]);

  if (detailQuery.isLoading) {
    return <LoadingState label={`Loading ${selectedTrack} metadata and schedules...`} />;
  }

  if (detailQuery.error) {
    return <ErrorBanner error={detailQuery.error} title="Failed to Load Track Metadata" />;
  }

  const detail = detailQuery.data;
  if (!detail) {
    return (
      <EmptyState
        title="No Track Metadata Found"
        description="Check system configuration for registered tracks."
      />
    );
  }

  const allModels = configQuery.data?.available_models ?? {};
  const modelsList = Object.entries(allModels)
    .filter(([, meta]) => meta.provider === provider)
    .map(([name]) => name);
  const trimmedIslandId = islandId.trim();
  const isIslandIdValid =
    trimmedIslandId.length === 0 || /^[a-zA-Z0-9_-]+$/.test(trimmedIslandId);
  const paretoByBench = new Map(
    (paretoQuery.data?.groups ?? []).map((grp) => [grp.benchmark_id, grp])
  );

  return (
    <div data-testid="page-tracks" className="space-y-4">
      {/* Track Segmented Switch & Mock/Live Mode Switch */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="pill-segmented inline-flex p-1">
          {(["track_a", "track_b"] as const).map((tid) => (
            <button
              key={tid}
              type="button"
              data-testid={`track-switch-${tid}`}
              aria-label={`Select ${tid}`}
              onClick={() => {
                setSelectedTrack(tid);
                setInspectedFile(null);
                setConflictInfo(null);
              }}
              className={clsx(
                "rounded-xl px-3.5 py-1.5 font-mono-tech text-xs font-semibold transition",
                selectedTrack === tid
                  ? tid === "track_a"
                    ? "btn-primary-soft text-white"
                    : "btn-amber-soft text-white"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              )}
            >
              {tid === "track_a"
                ? "Track A · LLM / VLM (Text & Multimodal · 3 Layers)"
                : "Track B · Vision (DETR / SAM 3 / SigLIP / ViT / YOLOX · 2 Layers · No Prompt)"}
            </button>
          ))}
        </div>

        <div className="pill-segmented inline-flex items-center p-1">
          <button
            type="button"
            data-testid="mode-switch-mock"
            aria-label="Use Mock Execution Mode"
            onClick={() => {
              setIsMock(true);
              setLiveConfirmed(false);
            }}
            className={clsx(
              "rounded-xl px-3.5 py-1.5 font-mono-tech text-xs font-semibold transition",
              isMock
                ? "text-[var(--accent-valid)] shadow-xs"
                : "text-[var(--text-secondary)]"
            )}
            style={
              isMock
                ? {
                    backgroundColor: "var(--pastel-mint-bg)",
                  }
                : undefined
            }
          >
            MOCK
          </button>
          <button
            type="button"
            data-testid="mode-switch-live"
            aria-label="Arm Live Execution Mode"
            onClick={() => setIsDangerModalOpen(true)}
            className={clsx(
              "rounded-xl px-3.5 py-1.5 font-mono-tech text-xs font-semibold transition",
              !isMock ? "btn-danger-soft text-white" : "text-[var(--text-secondary)]"
            )}
          >
            LIVE {!isMock ? `($${liveBudgetUsd.toFixed(2)})` : ""}
          </button>
        </div>
      </div>

      {/* 409 Single-Writer Lock Banner */}
      {conflictInfo ? (
        <div
          data-testid="conflict-lock-banner"
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--accent-track-b)] bg-[var(--accent-track-b)]/10 p-3 text-xs"
        >
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent-track-b)]" aria-hidden="true" />
            <div>
              <div className="font-semibold text-[var(--text-primary)]">
                409 Lock Active ({conflictInfo.lockKey || "track lock"})
              </div>
              <div className="text-[var(--text-secondary)]">{conflictInfo.message}</div>
            </div>
          </div>
          {conflictInfo.activeJobId ? (
            <button
              type="button"
              data-testid="btn-jump-active-job"
              aria-label="Jump to Active Locking Job"
              onClick={() => {
                openJobStream(conflictInfo.activeJobId, { expandDrawer: true });
                onNavigate("jobs", { jobId: conflictInfo.activeJobId });
              }}
              className="rounded border border-[var(--accent-track-b)] bg-[var(--accent-track-b)]/20 px-3 py-1.5 font-mono-tech text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--accent-track-b)]/30"
            >
              Jump to Job {conflictInfo.activeJobId.slice(0, 8)}
            </button>
          ) : null}
        </div>
      ) : null}

      {submitError ? <ErrorBanner error={submitError} title="Track Launch Failed" /> : null}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left Dynamic Launcher */}
        <section className="surface-card space-y-4 p-4 lg:col-span-5" data-testid="track-launcher">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Dynamic Execution Launcher
            </h2>
            <StatusBadge value={detail.fsm_state.status} />
          </div>

          <div className="space-y-3 text-xs">
            <div>
              <label
                htmlFor="track-benchmark-select"
                className="mb-1 block font-medium text-[var(--text-secondary)]"
              >
                Target Benchmark
              </label>
              <select
                id="track-benchmark-select"
                data-testid="track-benchmark-select"
                aria-label="Target Benchmark"
                value={selectedBenchmark}
                onChange={(e) => setSelectedBenchmark(e.target.value)}
                className="ui-input w-full px-3 py-1.5 font-mono-tech text-xs"
              >
                {detail.benchmarks.map((b) => (
                  <option key={b.benchmark_id} value={b.benchmark_id}>
                    {b.benchmark_id} ({b.tier})
                  </option>
                ))}
              </select>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label
                  htmlFor="track-rounds-input"
                  className="mb-1 block font-medium text-[var(--text-secondary)]"
                >
                  Evolution Rounds (1–20)
                </label>
                <input
                  id="track-rounds-input"
                  data-testid="track-rounds-input"
                  aria-label="Evolution Rounds"
                  type="number"
                  min={1}
                  max={20}
                  value={rounds}
                  onChange={(e) => setRounds(Math.max(1, Math.min(20, Number(e.target.value) || 1)))}
                  className="ui-input w-full px-3 py-1.5 font-mono-tech text-xs"
                />
              </div>

              <div>
                <label
                  htmlFor="track-island-input"
                  className="mb-1 block font-medium text-[var(--text-secondary)]"
                >
                  Island ID
                </label>
                <input
                  id="track-island-input"
                  data-testid="track-island-input"
                  aria-label="Island ID"
                  aria-invalid={!isIslandIdValid}
                  type="text"
                  value={islandId}
                  onChange={(e) => setIslandId(e.target.value)}
                  className="ui-input w-full px-3 py-1.5 font-mono-tech text-xs"
                />
                {!isIslandIdValid ? (
                  <p
                    data-testid="track-island-error"
                    role="alert"
                    className="mt-1 text-[11px] text-[var(--accent-danger)]"
                  >
                    Island ID may only contain letters, digits, hyphens, and underscores.
                  </p>
                ) : null}
              </div>
            </div>

            {isMock ? (
              <div>
                <label
                  htmlFor="track-mock-delay"
                  className="mb-1 block font-medium text-[var(--text-secondary)]"
                >
                  Optional Mock Delay (ms, 0–2000)
                </label>
                <input
                  id="track-mock-delay"
                  data-testid="track-mock-delay"
                  aria-label="Mock Delay Milliseconds"
                  type="number"
                  min={0}
                  max={2000}
                  step={50}
                  value={mockDelayMs}
                  onChange={(e) =>
                    setMockDelayMs(Math.max(0, Math.min(2000, Number(e.target.value) || 0)))
                  }
                  className="ui-input w-full px-3 py-1.5 font-mono-tech text-xs"
                />
              </div>
            ) : (
              <div className="space-y-3 rounded-xl border border-[var(--pastel-rose-border)] bg-[var(--pastel-rose-bg)] p-3">
                <div className="flex items-center gap-1.5 font-semibold text-[var(--accent-danger)]">
                  <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>LIVE Execution Armed (${liveBudgetUsd.toFixed(2)} cap)</span>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label htmlFor="track-provider-select" className="mb-1 block text-[var(--text-secondary)]">
                      Provider
                    </label>
                    <select
                      id="track-provider-select"
                      data-testid="track-provider-select"
                      aria-label="Live Provider"
                      value={provider}
                      onChange={(e) => {
                        setProvider(e.target.value as NonNullable<TrackRunRequest["provider"]>);
                        setSelectedModel("");
                      }}
                      className="ui-input w-full px-2.5 py-1.5 font-mono-tech text-xs"
                    >
                      <option value="openai">openai</option>
                      <option value="anthropic">anthropic</option>
                      <option value="local_cli">local_cli</option>
                    </select>
                  </div>

                  <div>
                    <label htmlFor="track-model-select" className="mb-1 block text-[var(--text-secondary)]">
                      Model Override
                    </label>
                    <select
                      id="track-model-select"
                      data-testid="track-model-select"
                      aria-label="Model Override"
                      value={selectedModel}
                      onChange={(e) => setSelectedModel(e.target.value)}
                      className="ui-input w-full px-2.5 py-1.5 font-mono-tech text-xs"
                    >
                      <option value="">Provider default</option>
                      {modelsList.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {provider === "local_cli" ? (
                  <div>
                    <label htmlFor="track-cli-agent" className="mb-1 block text-[var(--text-secondary)]">
                      Local CLI Agent
                    </label>
                    <select
                      id="track-cli-agent"
                      data-testid="track-cli-agent"
                      aria-label="Local CLI Agent"
                      value={cliAgent}
                      onChange={(e) => setCliAgent(e.target.value)}
                      className="ui-input w-full px-2.5 py-1.5 font-mono-tech text-xs"
                    >
                      {(configQuery.data?.local_cli_agents ?? ["agy"]).map((ag) => {
                        const ready = envQuery.data?.local_cli_agent_available?.[ag];
                        const suffix =
                          ready === undefined
                            ? ""
                            : ready
                              ? " (installed)"
                              : " (not on PATH)";
                        return (
                          <option key={ag} value={ag}>
                            {ag}
                            {suffix}
                          </option>
                        );
                      })}
                    </select>
                    {envQuery.data?.local_cli_agent_available?.[cliAgent] === false ? (
                      <div
                        data-testid="cli-missing-hint"
                        className="mt-1 text-[11px] text-[var(--accent-track-b)]"
                      >
                        {t(
                          `CLI '${cliAgent}' is not currently detected on PATH.`,
                          `当前 PATH 未检测到 CLI '${cliAgent}'，请先安装或切换其它智能体。`
                        )}
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            )}
          </div>

          <div className="space-y-2.5 pt-1">
            <div>
              <label
                htmlFor="track-user-prompt-input"
                className="mb-1 block font-medium text-[var(--text-secondary)]"
              >
                {t(
                  "User Optimization Prompt (optional, passed to fixed outer brain)",
                  "用户输入优化提示（可选，安全透传给固定外循环控制大脑）"
                )}
              </label>
              <textarea
                id="track-user-prompt-input"
                data-testid="track-user-prompt-input"
                aria-label="User Optimization Prompt"
                rows={2}
                maxLength={2000}
                value={userPrompt}
                onChange={(e) => setUserPrompt(e.target.value)}
                placeholder={t(
                  "e.g. Prioritize reducing hallucination and keep VRAM under 12 GB",
                  "例如：优先降低幻觉率与显存占用，保持通用能力不退化"
                )}
                className="ui-input w-full px-3 py-1.5 text-xs"
              />
            </div>

            {exportResultMsg ? (
              <div
                data-testid="export-result-banner"
                className="surface-inset border border-[var(--accent-valid)]/40 px-2.5 py-1.5 font-mono-tech text-[11px] text-[var(--accent-valid)]"
              >
                {exportResultMsg}
              </div>
            ) : null}

            <div className="flex flex-wrap gap-2.5">
              <button
                type="button"
                data-testid="btn-run-baseline"
                aria-label="Run Frozen Baseline"
                disabled={!selectedBenchmark || baselineMutation.isPending}
                onClick={() => baselineMutation.mutate()}
                className="btn-secondary-soft inline-flex flex-1 items-center justify-center gap-1.5 px-3 py-2 text-xs font-semibold"
              >
                <Play className="h-3.5 w-3.5 text-[var(--accent-valid)]" aria-hidden="true" />
                <span>{baselineMutation.isPending ? "Enqueuing..." : "Baseline"}</span>
              </button>

              <button
                type="button"
                data-testid="btn-run-evolution"
                aria-label="Run Evolution Cycle"
                disabled={!selectedBenchmark || !isIslandIdValid || runMutation.isPending}
                onClick={() => runMutation.mutate()}
                className="btn-primary-soft inline-flex flex-1 items-center justify-center gap-1.5 px-3 py-2 text-xs font-semibold"
              >
                <Zap className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{runMutation.isPending ? "Enqueuing..." : "Run Evolution"}</span>
              </button>

              <button
                type="button"
                data-testid="btn-export-track-model"
                aria-label="Export Converged Model"
                disabled={!selectedBenchmark || exportTrackMutation.isPending}
                onClick={() => exportTrackMutation.mutate()}
                className="btn-secondary-soft inline-flex items-center justify-center gap-1.5 px-3 py-2 text-xs font-semibold"
              >
                <Download className="h-3.5 w-3.5 text-[var(--accent-track-a)]" aria-hidden="true" />
                <span>{exportTrackMutation.isPending ? "Exporting..." : t("Export", "直接导出")}</span>
              </button>
            </div>
          </div>

          {/* Collapsible Diagnostics & Reconciliation Info */}
          <div className="border-t border-[var(--border-subtle)] pt-3">
            <button
              type="button"
              data-testid="btn-toggle-diagnostics"
              aria-label="Toggle Runner Diagnostics and Reconciliation Details"
              onClick={() => setShowDiagnostics((prev) => !prev)}
              className="flex w-full items-center justify-between text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              <span>Runner & Crash-Reconciliation Metadata</span>
              {showDiagnostics ? (
                <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              )}
            </button>
            {showDiagnostics ? (
              <div className="surface-inset mt-2 space-y-1 p-2.5 font-mono-tech text-[11px] text-[var(--text-secondary)]">
                <div>runner: {detail.spec.runner_module}</div>
                <div>baseline: {detail.spec.baseline_runner_module}</div>
                <div>judge: {detail.spec.judge_module}</div>
                <div className="text-[var(--text-muted)]">
                  Crash reconciliation executes automatically at API boot and before every evolution run.
                </div>
              </div>
            ) : null}
          </div>
        </section>

        {/* Right White-Box Axis Matrix & Benchmark Frontier Cards */}
        <div className="space-y-4 lg:col-span-7">
          <section className="surface-card p-4" data-testid="track-axis-matrix">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                White-Box Evolvable Axis Matrix
              </h2>
              <span className="font-mono-tech text-[11px] text-[var(--text-muted)]">
                max_cycles_per_axis={detail.schedule.max_cycles_per_axis}
              </span>
            </div>

            <div className="overflow-x-auto">
              <table className="table-observatory w-full text-left text-xs">
                <thead className="border-b border-[var(--border-subtle)] text-[var(--text-secondary)]">
                  <tr>
                    <th className="py-1.5 pr-3">Axis</th>
                    <th className="py-1.5 pr-3">Mutable Targets</th>
                    <th className="py-1.5">Description</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {detail.schedule.axes.map((axis, idx) => {
                    const cursorVal = selectedBenchmark
                      ? detail.fsm_state.benchmark_axis_cursors?.[selectedBenchmark]
                      : undefined;
                    const isNextAxis =
                      cursorVal !== undefined &&
                      cursorVal % detail.schedule.axes.length === idx;
                    return (
                      <tr key={axis.axis_id}>
                        <td className="py-2 pr-3 font-mono-tech font-semibold text-[var(--text-primary)]">
                          {axis.axis_id}
                          {isNextAxis ? (
                            <span className="ml-1.5 rounded bg-[#38BDF8]/20 px-1 py-0.5 text-[10px] text-[#38BDF8]">
                              NEXT
                            </span>
                          ) : null}
                        </td>
                        <td className="py-2 pr-3">
                          <div className="flex flex-wrap gap-1.5">
                            {axis.mutable_files.map((filePath, fileIdx) => (
                              <button
                                key={filePath}
                                type="button"
                                data-testid={`btn-inspect-axis-file-${idx}-${fileIdx}`}
                                aria-label={`Inspect ${filePath}`}
                                onClick={() => setInspectedFile(filePath)}
                                className="inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-1.5 py-0.5 font-mono-tech text-[11px] text-[var(--accent-track-a)] hover:border-[var(--accent-track-a)]"
                              >
                                <Code2 className="h-3 w-3 shrink-0" aria-hidden="true" />
                                <span>{filePath}</span>
                              </button>
                            ))}
                          </div>
                        </td>
                        <td className="py-2 text-[var(--text-secondary)]">
                          {axis.description || "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          <section className="surface-card p-4" data-testid="track-benchmark-cards">
            <h2 className="mb-3 text-sm font-semibold text-[var(--text-primary)]">
              Benchmark Constraints & Frontier Snapshot
            </h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {detail.benchmarks.map((bench) => {
                const grp = paretoByBench.get(bench.benchmark_id);
                const best = grp?.frontier_experiments[0];
                return (
                  <div key={bench.benchmark_id} className="surface-inset card-3d-hover space-y-1.5 p-3 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-mono-tech font-semibold text-[var(--text-primary)]">
                        {bench.benchmark_id}
                      </span>
                      <StatusBadge value={bench.tier} />
                    </div>
                    <div className="font-mono-tech text-[11px] text-[var(--text-secondary)]">
                      min_fps ≥ {bench.min_fps} · max_vram ≤ {bench.max_vram_mb} MB
                    </div>
                    <div className="text-[11px] text-[var(--text-muted)]">
                      {grp
                        ? `Valid ${grp.valid_experiments}/${grp.total_experiments} · Frontier ${grp.frontier_experiments.length}`
                        : "No experiments recorded yet"}
                    </div>
                    {best ? (
                      <div className="font-mono-tech text-[11px] text-[var(--accent-valid)]">
                        Top #{best.experiment_id}: score={best.primary_score.toFixed(4)} · fps=
                        {best.effective_fps.toFixed(1)}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </section>

          <section className="surface-card p-4" data-testid="external-repos-panel">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <GitBranch className="h-4 w-4 text-[var(--accent-track-a)]" aria-hidden="true" />
                <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                  External GitHub Training Repositories ({selectedTrack})
                </h2>
              </div>
              <button
                type="button"
                data-testid="btn-open-external-modal"
                aria-label="Mount External GitHub Training Repo"
                onClick={openCreateExternalModal}
                className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-xs font-medium"
              >
                <PlusCircle className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("Mount Repo", "挂载外部仓库")}</span>
              </button>
            </div>

            {extValidationMsg ? (
              <div
                data-testid="external-repo-validation-msg"
                className="surface-inset mb-3 px-2.5 py-1.5 font-mono-tech text-[11px] text-[var(--text-secondary)]"
              >
                {extValidationMsg}
              </div>
            ) : null}

            <div className="space-y-2">
              {(externalReposQuery.data?.repos ?? [])
                .filter((item) => item.spec.track_id === selectedTrack)
                .map((item) => (
                  <div
                    key={item.spec.repo_id}
                    data-testid={`external-repo-card-${item.spec.repo_id}`}
                    className="surface-inset card-3d-hover flex flex-col gap-2 p-3 text-xs"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono-tech font-semibold text-[var(--text-primary)]">
                            {item.spec.display_name}
                          </span>
                          <StatusBadge
                            value={item.valid ? "MOUNTED" : "TEMPLATE"}
                            variant={item.valid ? "valid" : "neutral"}
                          />
                          <StatusBadge
                            value={item.is_builtin ? "BUILTIN" : "CUSTOM"}
                            variant={item.is_builtin ? "neutral" : "track_a"}
                          />
                          <StatusBadge value={`${item.spec.mutable_axes.length} LAYERS`} />
                          <StatusBadge
                            value={(item.spec.output_parser?.format ?? "json").toUpperCase()}
                            variant="neutral"
                          />
                          {item.spec.smoke_entrypoint && item.spec.smoke_entrypoint.length > 0 ? (
                            <StatusBadge value="SMOKE" variant="track_a" />
                          ) : null}
                          <StatusBadge
                            value={item.spec.license_spdx}
                            variant={
                              /AGPL|GPL|LGPL|SSPL|BUSL/i.test(item.spec.license_spdx)
                                ? "danger"
                                : /MIT|Apache-2\.0|BSD|ISC/i.test(item.spec.license_spdx)
                                  ? "valid"
                                  : "neutral"
                            }
                          />
                          <StatusBadge
                            value={
                              item.spec.pipeline_status === "codified_locked"
                                ? "CODIFIED LOCKED"
                                : item.spec.pipeline_status === "analyzed"
                                  ? "ANALYZED"
                                  : "DRAFT"
                            }
                            variant={
                              item.spec.pipeline_status === "codified_locked"
                                ? "valid"
                                : item.spec.pipeline_status === "analyzed"
                                  ? "track_a"
                                  : "neutral"
                            }
                          />
                        </div>
                        <div className="font-mono-tech text-[11px] text-[var(--text-muted)]">
                          {item.spec.repo_id} · family={item.spec.model_family}
                          {item.spec.train_timeout_sec
                            ? ` · timeout=${item.spec.train_timeout_sec}s`
                            : ""}
                        </div>
                        <div className="flex flex-wrap gap-1 font-mono-tech text-[10px] text-[var(--text-secondary)]">
                          <span>modes: {item.spec.training_modes.join(", ")}</span>
                          <span>·</span>
                          <span>paradigms: {item.spec.learning_paradigms.join(", ")}</span>
                        </div>
                        <div className="truncate font-mono-tech text-[10px] text-[var(--text-muted)]">
                          cmd: {item.spec.train_entrypoint.join(" ")}
                        </div>
                        {item.issues.length > 0 ? (
                          <div className="text-[11px] text-[var(--accent-track-b)]">
                            {item.issues.join("; ")}
                          </div>
                        ) : null}
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        <button
                          type="button"
                          data-testid={`btn-edit-ext-${item.spec.repo_id}`}
                          aria-label={`Edit ${item.spec.repo_id}`}
                          onClick={() => openEditExternalModal(item.spec)}
                          className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px]"
                        >
                          <Edit3 className="h-3 w-3" aria-hidden="true" />
                          <span>Edit</span>
                        </button>
                        {!item.is_builtin ? (
                          <button
                            type="button"
                            data-testid={`btn-delete-ext-${item.spec.repo_id}`}
                            aria-label={`Delete ${item.spec.repo_id}`}
                            disabled={deleteExternalMutation.isPending}
                            onClick={() => deleteExternalMutation.mutate(item.spec.repo_id)}
                            className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] text-[var(--accent-danger)]"
                          >
                            <Trash2 className="h-3 w-3" aria-hidden="true" />
                            <span>Delete</span>
                          </button>
                        ) : null}
                        <button
                          type="button"
                          data-testid={`btn-validate-ext-${item.spec.repo_id}`}
                          onClick={() =>
                            validateExternalMutation.mutate({
                              spec: item.spec,
                              unlockCodified: false,
                            })
                          }
                          className="btn-secondary-soft rounded-full px-2.5 py-1 text-[11px]"
                        >
                          Validate
                        </button>
                        {item.spec.pipeline_status !== "codified_locked" && item.mounted ? (
                          <button
                            type="button"
                            data-testid={`btn-codify-ext-${item.spec.repo_id}`}
                            disabled={codifyExternalMutation.isPending}
                            onClick={() => codifyExternalMutation.mutate(item.spec.repo_id)}
                            className="btn-secondary-soft rounded-full px-2.5 py-1 text-[11px] font-medium text-[var(--accent-valid)]"
                          >
                            Codify & Lock
                          </button>
                        ) : null}
                        {isMock || Boolean(item.spec.sealed_holdout_entrypoint) ? (
                          <button
                            type="button"
                            data-testid={`btn-external-holdout-${item.spec.repo_id}`}
                            disabled={holdoutExternalMutation.isPending}
                            onClick={() => holdoutExternalMutation.mutate(item.spec.repo_id)}
                            className="btn-secondary-soft rounded-full px-2.5 py-1 text-[11px] font-medium text-[var(--accent-track-b)]"
                          >
                            {t("Holdout Eval", "封存终检")}
                          </button>
                        ) : null}
                        <button
                          type="button"
                          data-testid={`btn-export-ext-${item.spec.repo_id}`}
                          disabled={exportExternalMutation.isPending}
                          onClick={() => exportExternalMutation.mutate(item.spec.repo_id)}
                          className="btn-secondary-soft inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px]"
                        >
                          <Download className="h-3 w-3" aria-hidden="true" />
                          <span>{t("Export", "导出")}</span>
                        </button>
                        <button
                          type="button"
                          data-testid={`btn-run-ext-${item.spec.repo_id}`}
                          disabled={runExternalMutation.isPending}
                          onClick={() => runExternalMutation.mutate(item.spec.repo_id)}
                          className="btn-primary-soft rounded-full px-3 py-1 text-[11px] font-semibold"
                        >
                          Run External Loop
                        </button>
                      </div>
                    </div>
                  </div>
                ))}
            </div>
          </section>
        </div>
      </div>

      {latestComparison ? (
        <GenerationalComparisonPanel
          testId="tracks-generational-comparison"
          title={t(
            `Latest Generational Comparison (${selectedTrack})`,
            `最近一次代际对比结果（${selectedTrack}）`
          )}
          subtitle={`${latestComparison.job.kind} · job ${latestComparison.job.job_id.slice(0, 12)}`}
          rows={latestComparison.rows}
          higherIsBetter={latestComparison.higherIsBetter}
          hardCaseFeedback={
            (latestComparison.job.result_payload?.hard_case_feedback as
              | HardCaseFeedbackSummary
              | null
              | undefined) ?? null
          }
        />
      ) : null}

      {/* White-Box Axis File Inspector Drawer */}
      {inspectedFile ? (
        <div
          className="modal-backdrop-3d fixed inset-0 z-40"
          onClick={() => setInspectedFile(null)}
        >
          <div
            data-testid="axis-file-inspector"
            role="dialog"
            aria-modal="true"
            aria-label={`Inspect ${inspectedFile}`}
            onClick={(e) => e.stopPropagation()}
            className="drawer-panel-3d surface-card fixed inset-y-3 right-3 z-40 flex w-[calc(100%-24px)] max-w-2xl flex-col bg-[var(--bg-surface-solid)] shadow-2xl"
          >
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-4 py-3">
            <div className="min-w-0">
              <div className="truncate font-mono-tech text-sm font-semibold text-[var(--text-primary)]">
                {inspectedFile}
              </div>
              {axisFileQuery.data ? (
                <div className="mt-0.5 flex flex-wrap gap-2 font-mono-tech text-[11px] text-[var(--text-muted)]">
                  <span>axis: {axisFileQuery.data.axis_id}</span>
                  <span>ref: {axisFileQuery.data.source_ref}</span>
                  {axisFileQuery.data.evolve_start_line !== null &&
                  axisFileQuery.data.evolve_end_line !== null ? (
                    <span className="text-[var(--accent-valid)]">
                      EVOLVE-BLOCK: L{axisFileQuery.data.evolve_start_line}–L
                      {axisFileQuery.data.evolve_end_line}
                    </span>
                  ) : null}
                </div>
              ) : null}
            </div>
            <button
              type="button"
              data-testid="btn-close-axis-inspector"
              aria-label="Close Axis File Inspector"
              onClick={() => setInspectedFile(null)}
              className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
          <div className="flex-1 overflow-y-auto p-4 font-mono-tech text-xs">
            {axisFileQuery.isLoading ? (
              <LoadingState label="Loading white-box axis file..." />
            ) : axisFileQuery.error ? (
              <ErrorBanner error={axisFileQuery.error} title="Failed to Load Axis File" />
            ) : axisFileQuery.data ? (
              <div className="surface-inset overflow-x-auto bg-[var(--bg-canvas)] p-3">
                {axisFileQuery.data.content.split(/\r?\n/).map((line, i) => {
                  const lineNo = i + 1;
                  const s = axisFileQuery.data?.evolve_start_line;
                  const e = axisFileQuery.data?.evolve_end_line;
                  const inEvolveBlock = s != null && e != null && lineNo >= s && lineNo <= e;
                  return (
                    <div
                      key={lineNo}
                      className={clsx(
                        "flex gap-3 whitespace-pre px-1 leading-5",
                        inEvolveBlock && "bg-[#10B981]/10"
                      )}
                    >
                      <span className="w-8 shrink-0 select-none text-right text-[var(--text-muted)]">
                        {lineNo}
                      </span>
                      <span
                        className={
                          inEvolveBlock
                            ? "text-[var(--text-primary)]"
                            : "text-[var(--text-secondary)]"
                        }
                      >
                        {line}
                      </span>
                    </div>
                  );
                })}
              </div>
            ) : null}
          </div>
          </div>
        </div>
      ) : null}

      {extModalOpen ? (
        <div
          data-testid="external-repo-modal"
          role="dialog"
          aria-modal="true"
          aria-label="Mount External GitHub Training Repo"
          className="modal-backdrop-3d fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <div className="modal-panel-3d surface-card max-h-[90vh] w-full max-w-2xl space-y-4 overflow-y-auto p-5 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                {extEditingRepoId
                  ? t(`Edit External Repo (${extEditingRepoId})`, `编辑外部训练仓库（${extEditingRepoId}）`)
                  : t(
                      `Mount External GitHub Training Repository (${extTrackId})`,
                      `挂载外部 GitHub 训练仓库（${extTrackId}）`
                    )}
              </h3>
              <button
                type="button"
                aria-label="Close Mount External Repo Modal"
                onClick={() => setExtModalOpen(false)}
                className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            {extTrackId === "track_b" ? (
              <div className="rounded border border-[var(--accent-track-b)]/40 bg-[var(--accent-track-b)]/10 px-3 py-1.5 text-[11px] text-[var(--text-secondary)]">
                {t(
                  "Track B enforces a maximum of 2 pure-training layers with zero prompt/harness layer.",
                  "Track B（视觉基础模型）严格限制最多 2 层纯训练优化，不包含提示词/Harness 层。"
                )}
              </div>
            ) : null}

            {extModalError ? (
              <ErrorBanner error={extModalError} title="External Repo Error" />
            ) : null}

            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">Repo ID</label>
                  <input
                    type="text"
                    data-testid="ext-repo-id-input"
                    value={extRepoId}
                    disabled={Boolean(extEditingRepoId)}
                    onChange={(e) => setExtRepoId(e.target.value)}
                    placeholder="my_qwen_or_detr_repo"
                    className="ui-input w-full px-3 py-1.5 font-mono-tech disabled:opacity-60"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">Display Name</label>
                  <input
                    type="text"
                    data-testid="ext-display-name-input"
                    value={extDisplayName}
                    onChange={(e) => setExtDisplayName(e.target.value)}
                    placeholder="Custom Training Repo"
                    className="ui-input w-full px-3 py-1.5"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">Model Family</label>
                  <input
                    type="text"
                    data-testid="ext-model-family-input"
                    value={extModelFamily}
                    onChange={(e) => setExtModelFamily(e.target.value)}
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">Git Ref</label>
                  <input
                    type="text"
                    data-testid="ext-git-ref-input"
                    value={extGitRef}
                    onChange={(e) => setExtGitRef(e.target.value)}
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">License (SPDX)</label>
                  <select
                    data-testid="ext-license-select"
                    value={extLicense}
                    onChange={(e) => setExtLicense(e.target.value)}
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  >
                    {extLicense &&
                    !ALLOWED_LICENSES.includes(extLicense as (typeof ALLOWED_LICENSES)[number]) ? (
                      <option value={extLicense}>{extLicense}</option>
                    ) : null}
                    {ALLOWED_LICENSES.map((lic) => (
                      <option key={lic} value={lic}>
                        {lic}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    GitHub URL (https)
                  </label>
                  <input
                    type="text"
                    data-testid="ext-github-url-input"
                    value={extGithubUrl}
                    onChange={(e) => setExtGithubUrl(e.target.value)}
                    placeholder="https://github.com/org/repo"
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    Local Mounted Path
                  </label>
                  <div className="flex gap-1.5">
                    <input
                      type="text"
                      data-testid="ext-local-path-input"
                      value={extLocalPath}
                      onChange={(e) => setExtLocalPath(e.target.value)}
                      className="ui-input w-full px-3 py-1.5 font-mono-tech"
                    />
                    <button
                      type="button"
                      data-testid="btn-analyze-ext"
                      disabled={analyzeExternalMutation.isPending || !extLocalPath.trim()}
                      onClick={() => analyzeExternalMutation.mutate()}
                      className="btn-secondary-soft shrink-0 rounded-xl px-3 py-1.5 text-[11px] font-semibold text-[var(--accent-track-a)]"
                    >
                      {analyzeExternalMutation.isPending ? "Analyzing..." : "Analyze"}
                    </button>
                  </div>
                </div>
              </div>

              <div>
                <label className="mb-1 block text-[var(--text-secondary)]">
                  Train Entrypoint Command
                </label>
                <input
                  type="text"
                  data-testid="ext-entrypoint-input"
                  value={extEntrypoint}
                  onChange={(e) => setExtEntrypoint(e.target.value)}
                  className="ui-input w-full px-3 py-1.5 font-mono-tech"
                />
              </div>

              <div>
                <label className="mb-1 block text-[var(--text-secondary)]">
                  Smoke Dry-Run Entrypoint (optional pre-flight)
                </label>
                <input
                  type="text"
                  data-testid="ext-smoke-entrypoint-input"
                  value={extSmokeEntrypoint}
                  onChange={(e) => setExtSmokeEntrypoint(e.target.value)}
                  placeholder="python train.py --max-steps 2"
                  className="ui-input w-full px-3 py-1.5 font-mono-tech"
                />
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    Eval Entrypoint (optional)
                  </label>
                  <input
                    type="text"
                    data-testid="ext-eval-entrypoint-input"
                    value={extEvalEntrypoint}
                    onChange={(e) => setExtEvalEntrypoint(e.target.value)}
                    placeholder="python eval.py --metrics-out {metrics_path}"
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    Sealed Holdout Entrypoint (optional)
                  </label>
                  <input
                    type="text"
                    data-testid="ext-holdout-entrypoint-input"
                    value={extHoldoutEntrypoint}
                    onChange={(e) => setExtHoldoutEntrypoint(e.target.value)}
                    placeholder="python eval_holdout.py --metrics-out {metrics_path}"
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    Min Promotion Delta
                  </label>
                  <input
                    type="number"
                    min={0}
                    step="0.001"
                    data-testid="ext-min-delta-input"
                    value={extMinPromotionDelta}
                    onChange={(e) => setExtMinPromotionDelta(e.target.value)}
                    placeholder="0.002"
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    Max Local OOM Retries (0–5)
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={5}
                    data-testid="ext-max-oom-retries-input"
                    value={extMaxOomRetries}
                    onChange={(e) => setExtMaxOomRetries(e.target.value)}
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    Confirm Seeds (comma-separated)
                  </label>
                  <input
                    type="text"
                    data-testid="ext-confirm-seeds-input"
                    value={extConfirmSeeds}
                    onChange={(e) => setExtConfirmSeeds(e.target.value)}
                    placeholder="42, 1337"
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    Max VRAM (MB, optional)
                  </label>
                  <input
                    type="number"
                    min={1}
                    data-testid="ext-max-vram-input"
                    value={extMaxVramMb}
                    onChange={(e) => setExtMaxVramMb(e.target.value)}
                    placeholder="16000"
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    Target Score (optional)
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    data-testid="ext-target-score-input"
                    value={extTargetScore}
                    onChange={(e) => setExtTargetScore(e.target.value)}
                    placeholder="0.90"
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    Export Entrypoint (optional)
                  </label>
                  <input
                    type="text"
                    data-testid="ext-export-entrypoint-input"
                    value={extExportEntrypoint}
                    onChange={(e) => setExtExportEntrypoint(e.target.value)}
                    placeholder="python export.py --out {export_dir}"
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    Metrics Path ({extOutputParser.format} · {extOutputParser.source})
                  </label>
                  <input
                    type="text"
                    data-testid="ext-metrics-path-input"
                    value={extMetricsPath}
                    onChange={(e) => setExtMetricsPath(e.target.value)}
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[var(--text-secondary)]">
                    Primary Score Key
                  </label>
                  <input
                    type="text"
                    data-testid="ext-primary-key-input"
                    value={extPrimaryKey}
                    onChange={(e) => setExtPrimaryKey(e.target.value)}
                    className="ui-input w-full px-3 py-1.5 font-mono-tech"
                  />
                </div>
                <label className="mt-5 flex cursor-pointer items-center gap-2 text-[var(--text-secondary)]">
                  <input
                    type="checkbox"
                    checked={extHigherBetter}
                    onChange={(e) => setExtHigherBetter(e.target.checked)}
                    className="h-3.5 w-3.5 accent-[#38BDF8]"
                  />
                  <span>higher_is_better</span>
                </label>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <div className="mb-1 text-[var(--text-secondary)]">Training Modes</div>
                  <div className="flex flex-wrap gap-2">
                    {TRAINING_MODE_OPTIONS.map((mode) => (
                      <label key={mode} className="flex items-center gap-1 font-mono-tech text-[11px]">
                        <input
                          type="checkbox"
                          checked={extTrainingModes.includes(mode)}
                          onChange={(e) => {
                            setExtTrainingModes((prev) =>
                              e.target.checked
                                ? [...prev, mode]
                                : prev.filter((item) => item !== mode)
                            );
                          }}
                          className="h-3 w-3 accent-[#38BDF8]"
                        />
                        <span>{mode}</span>
                      </label>
                    ))}
                  </div>
                </div>
                <div>
                  <div className="mb-1 text-[var(--text-secondary)]">Learning Paradigms</div>
                  <div className="flex flex-wrap gap-2">
                    {LEARNING_PARADIGM_OPTIONS.map((paradigm) => (
                      <label key={paradigm} className="flex items-center gap-1 font-mono-tech text-[11px]">
                        <input
                          type="checkbox"
                          checked={extParadigms.includes(paradigm)}
                          onChange={(e) => {
                            setExtParadigms((prev) =>
                              e.target.checked
                                ? [...prev, paradigm]
                                : prev.filter((item) => item !== paradigm)
                            );
                          }}
                          className="h-3 w-3 accent-[#38BDF8]"
                        />
                        <span>{paradigm}</span>
                      </label>
                    ))}
                  </div>
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-[var(--text-secondary)]">
                  <span>
                    Mutable Axes ({extAxes.length}/{extTrackId === "track_b" ? 2 : 3})
                  </span>
                  {extAxes.length < (extTrackId === "track_b" ? 2 : 3) ? (
                    <button
                      type="button"
                      data-testid="btn-add-ext-axis"
                      onClick={() => {
                        setExtAxes((prev) => [
                          ...prev,
                          {
                            axis_id: `axis_${prev.length + 1}`,
                            mutable_files: ["rsi_recipes/recipe.py"],
                            description: "",
                          },
                        ]);
                        setExtAxisFilesText((prev) => [...prev, "rsi_recipes/recipe.py"]);
                      }}
                      className="btn-secondary-soft rounded-full px-2.5 py-0.5 text-[10px] font-medium"
                    >
                      + Add Axis
                    </button>
                  ) : null}
                </div>
                {extAxes.map((ax, idx) => (
                  <div key={idx} className="flex items-center gap-2">
                    <input
                      type="text"
                      aria-label={`Axis ${idx + 1} ID`}
                      value={ax.axis_id}
                      onChange={(e) => {
                        const val = e.target.value;
                        setExtAxes((prev) =>
                          prev.map((item, i) => (i === idx ? { ...item, axis_id: val } : item))
                        );
                      }}
                      className="ui-input w-2/5 px-2.5 py-1 font-mono-tech text-[11px]"
                    />
                    <input
                      type="text"
                      aria-label={`Axis ${idx + 1} Mutable Files`}
                      data-testid={`ext-axis-files-input-${idx}`}
                      value={extAxisFilesText[idx] ?? ax.mutable_files.join(", ")}
                      onChange={(e) => {
                        const val = e.target.value;
                        setExtAxisFilesText((prev) =>
                          prev.map((item, i) => (i === idx ? val : item))
                        );
                      }}
                      placeholder="path/a.py, path/b.yaml"
                      className="ui-input flex-1 px-2.5 py-1 font-mono-tech text-[11px]"
                    />
                    {extAxes.length > 1 ? (
                      <button
                        type="button"
                        aria-label={`Remove Axis ${idx + 1}`}
                        onClick={() => {
                          setExtAxes((prev) => prev.filter((_, i) => i !== idx));
                          setExtAxisFilesText((prev) => prev.filter((_, i) => i !== idx));
                        }}
                        className="btn-secondary-soft rounded-lg px-1.5 py-1 text-[10px] text-[var(--accent-danger)]"
                      >
                        <X className="h-3 w-3" aria-hidden="true" />
                      </button>
                    ) : null}
                  </div>
                ))}
              </div>

              {extEditingBaseSpec?.pipeline_status === "codified_locked" ? (
                <label className="flex cursor-pointer items-center gap-2 rounded border border-[var(--accent-track-b)]/40 bg-[var(--accent-track-b)]/10 px-2.5 py-1.5 text-[11px] text-[var(--text-primary)]">
                  <input
                    type="checkbox"
                    data-testid="ext-unlock-codified-checkbox"
                    checked={extUnlockCodified}
                    onChange={(e) => setExtUnlockCodified(e.target.checked)}
                    className="h-3.5 w-3.5 accent-[#F59E0B]"
                  />
                  <span>Unlock codified_locked pipeline to overwrite changes</span>
                </label>
              ) : null}
            </div>

            {extModalValidation ? (
              <div
                data-testid="ext-modal-validation-msg"
                className="surface-inset px-2.5 py-1.5 font-mono-tech text-[11px] text-[var(--text-secondary)]"
              >
                {extModalValidation}
              </div>
            ) : null}

            <div className="flex flex-wrap justify-between gap-2">
              <button
                type="button"
                data-testid="btn-modal-validate-ext"
                disabled={
                  !extRepoId.trim() ||
                  !extDisplayName.trim() ||
                  !extLocalPath.trim() ||
                  validateExternalMutation.isPending
                }
                onClick={() =>
                  validateExternalMutation.mutate({
                    spec: buildExternalSpec(),
                    unlockCodified: extUnlockCodified,
                  })
                }
                className="btn-secondary-soft px-3.5 py-1.5 text-xs font-medium"
              >
                {validateExternalMutation.isPending ? "Validating..." : "Validate Spec"}
              </button>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setExtModalOpen(false)}
                  className="btn-secondary-soft px-3.5 py-1.5 text-xs font-medium text-[var(--text-secondary)]"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  data-testid="btn-submit-ext-repo"
                  disabled={
                    !extRepoId.trim() ||
                    !extDisplayName.trim() ||
                    !extLocalPath.trim() ||
                    registerExternalMutation.isPending
                  }
                  onClick={() =>
                    registerExternalMutation.mutate({
                      spec: buildExternalSpec(),
                      unlockCodified: extUnlockCodified,
                    })
                  }
                  className="btn-primary-soft px-4 py-1.5 text-xs font-semibold"
                >
                  {registerExternalMutation.isPending
                    ? "Saving..."
                    : extEditingRepoId
                      ? "Save Changes"
                      : "Register Repo"}
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      <LiveDangerModal
        isOpen={isDangerModalOpen}
        defaultBudgetUsd={configQuery.data?.run_budget_usd ?? 1.0}
        onCancel={() => setIsDangerModalOpen(false)}
        onConfirm={(budget) => {
          setLiveBudgetUsd(budget);
          setLiveConfirmed(true);
          setIsMock(false);
          setIsDangerModalOpen(false);
        }}
      />
    </div>
  );
}
