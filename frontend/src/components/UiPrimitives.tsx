import React, { useEffect, useRef, useState } from "react";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { BarChart, LineChart, ScatterChart } from "echarts/charts";
import {
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TitleComponent,
  TooltipComponent,
} from "echarts/components";
import { SVGRenderer } from "echarts/renderers";
import { AlertTriangle, Check, Copy, Inbox, Loader2 } from "lucide-react";
import { clsx } from "clsx";
import { RsiApiClientError } from "../api/client";

echarts.use([
  ScatterChart,
  BarChart,
  LineChart,
  TitleComponent,
  TooltipComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  SVGRenderer,
]);

export function ErrorBanner({
  error,
  title = "Request Error",
  action,
  testId = "error-banner",
}: {
  error: unknown;
  title?: string;
  action?: React.ReactNode;
  testId?: string;
}): React.JSX.Element {
  const isRsi = error instanceof RsiApiClientError;
  const message = error instanceof Error ? error.message : String(error ?? "Unknown error");
  const [copiedReqId, setCopiedReqId] = useState(false);

  return (
    <div
      data-testid={testId}
      role="alert"
      className="rounded-lg border border-[var(--accent-danger)]/50 bg-[var(--accent-danger)]/10 p-3 text-sm"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent-danger)]" aria-hidden="true" />
          <div className="space-y-1">
            <div className="font-semibold text-[var(--text-primary)]">
              {title}
              {isRsi ? (
                <span className="ml-2 font-mono-tech text-xs text-[var(--accent-danger)]">
                  HTTP {error.status} · {error.code}
                </span>
              ) : null}
            </div>
            <p className="text-xs text-[var(--text-secondary)]">{message}</p>
            {isRsi && error.requestId ? (
              <div className="flex items-center gap-2 font-mono-tech text-[11px] text-[var(--text-muted)]">
                <span>request_id: {error.requestId}</span>
                <button
                  type="button"
                  data-testid="btn-copy-request-id"
                  aria-label="Copy Request ID"
                  onClick={() => {
                    void navigator.clipboard?.writeText(error.requestId).catch(() => {
                      // Clipboard write may be denied in restricted browser contexts
                    });
                    setCopiedReqId(true);
                    window.setTimeout(() => setCopiedReqId(false), 1500);
                  }}
                  className="inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] px-1.5 py-0.5 text-[10px] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
                >
                  {copiedReqId ? (
                    <Check className="h-2.5 w-2.5 text-[var(--accent-valid)]" aria-hidden="true" />
                  ) : (
                    <Copy className="h-2.5 w-2.5" aria-hidden="true" />
                  )}
                  <span>{copiedReqId ? "Copied" : "Copy"}</span>
                </button>
              </div>
            ) : null}
          </div>
        </div>
        {action ? <div className="shrink-0">{action}</div> : null}
      </div>
    </div>
  );
}

export function LoadingState({
  label = "Loading observatory telemetry...",
}: {
  label?: string;
}): React.JSX.Element {
  return (
    <div
      data-testid="loading-state"
      className="surface-card flex items-center justify-center gap-2 p-8 text-sm text-[var(--text-secondary)]"
    >
      <Loader2 className="h-4 w-4 animate-spin text-[var(--accent-track-a)]" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}): React.JSX.Element {
  return (
    <div
      data-testid="empty-state"
      className="surface-card flex flex-col items-center justify-center gap-2 p-8 text-center"
    >
      <Inbox className="h-6 w-6 text-[var(--text-muted)]" aria-hidden="true" />
      <h3 className="text-sm font-semibold text-[var(--text-primary)]">{title}</h3>
      <p className="max-w-md text-xs text-[var(--text-secondary)]">{description}</p>
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}

export function StatusBadge({
  value,
  variant,
  className,
  testId,
}: {
  value: string;
  variant?: "track_a" | "track_b" | "valid" | "danger" | "cooldown" | "neutral";
  className?: string;
  testId?: string;
}): React.JSX.Element {
  const resolved = variant ?? inferBadgeVariant(value);
  const styleMap: Record<NonNullable<typeof variant>, string> = {
    track_a: "border-[#38BDF8]/40 bg-[#38BDF8]/15 text-[#38BDF8]",
    track_b: "border-[#F59E0B]/40 bg-[#F59E0B]/15 text-[#F59E0B]",
    valid: "border-[#10B981]/40 bg-[#10B981]/15 text-[#10B981]",
    danger: "border-[#EF4444]/40 bg-[#EF4444]/15 text-[#EF4444]",
    cooldown: "border-[#8B5CF6]/40 bg-[#8B5CF6]/15 text-[#8B5CF6]",
    neutral: "border-[var(--border-strong)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]",
  };

  return (
    <span
      data-testid={testId}
      className={clsx(
        "inline-flex items-center rounded border px-2 py-0.5 font-mono-tech text-[11px] font-medium",
        styleMap[resolved],
        className
      )}
    >
      {value}
    </span>
  );
}

function inferBadgeVariant(
  raw: string
): "track_a" | "track_b" | "valid" | "danger" | "cooldown" | "neutral" {
  const norm = raw.toUpperCase();
  if (norm === "TRACK_A") return "track_a";
  if (norm === "TRACK_B") return "track_b";
  if (
    norm === "VALID" ||
    norm === "FRONTIER" ||
    norm === "ACCEPT_MERGE" ||
    norm === "SUCCEEDED" ||
    norm === "VERIFIED" ||
    norm === "IDLE"
  ) {
    return "valid";
  }
  if (
    norm === "INVALID" ||
    norm === "VETOED" ||
    norm === "ROLLBACK_REGRESSION" ||
    norm === "FAILED" ||
    norm === "UNVERIFIED" ||
    norm === "LIVE"
  ) {
    return "danger";
  }
  if (
    norm === "COOLDOWN" ||
    norm === "REJECT_FLAT" ||
    norm === "PENDING_AB_EVAL" ||
    norm === "QUEUED" ||
    norm === "RUNNING"
  ) {
    return "cooldown";
  }
  return "neutral";
}

export function SvgEChart({
  option,
  height = 300,
  testId,
  ariaLabel,
  onPointClick,
}: {
  option: EChartsCoreOption;
  height?: number;
  testId: string;
  ariaLabel: string;
  onPointClick?: (params: { dataIndex: number; seriesName?: string; data?: unknown }) => void;
}): React.JSX.Element {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.EChartsType | null>(null);
  const clickRef = useRef(onPointClick);
  clickRef.current = onPointClick;

  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return;
    }

    const instance = echarts.init(el, undefined, { renderer: "svg" });
    chartRef.current = instance;

    instance.on("click", (params) => {
      if (clickRef.current) {
        clickRef.current({
          dataIndex: params.dataIndex,
          seriesName: params.seriesName,
          data: params.data,
        });
      }
    });

    const observer = new ResizeObserver(() => {
      instance.resize();
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      instance.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (chartRef.current) {
      chartRef.current.setOption(option, { notMerge: true });
    }
  }, [option]);

  return (
    <div
      ref={containerRef}
      data-testid={testId}
      aria-label={ariaLabel}
      role="img"
      style={{ height: `${height}px`, width: "100%" }}
    />
  );
}
