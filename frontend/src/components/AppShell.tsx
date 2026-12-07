import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  BookOpen,
  Cpu,
  GitBranch,
  Layers,
  Lock,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  ScatterChart,
  ShieldAlert,
  ShieldCheck,
  Sun,
} from "lucide-react";
import { clsx } from "clsx";
import { useAuth } from "../state/auth";
import { useSse } from "../state/sseStore";
import { SseDrawer } from "./SseDrawer";
import { StatusBadge } from "./UiPrimitives";

export type AppRoute = "overview" | "tracks" | "pareto" | "meta" | "knowledge" | "jobs";

interface NavItem {
  id: AppRoute;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

const NAV_ITEMS: readonly NavItem[] = [
  { id: "overview", label: "Overview", icon: Layers },
  { id: "tracks", label: "Tracks Studio", icon: Cpu },
  { id: "pareto", label: "Pareto & Ledger", icon: ScatterChart },
  { id: "meta", label: "Meta & Harness", icon: GitBranch },
  { id: "knowledge", label: "Knowledge", icon: BookOpen },
  { id: "jobs", label: "Jobs & Stream", icon: Activity },
];

export function AppShell({
  activeRoute,
  onNavigate,
  children,
}: {
  activeRoute: AppRoute;
  onNavigate: (route: AppRoute, options?: { jobId?: string }) => void;
  children: React.ReactNode;
}): React.JSX.Element {
  const {
    isUnlocked,
    apiClient,
    theme,
    toggleTheme,
    manifestStatus,
    reverifyManifest,
    lockSession,
  } = useAuth();
  const { clearAllStreams } = useSse();
  const [collapsed, setCollapsed] = useState(false);

  const jobsQuery = useQuery({
    queryKey: ["jobs", "summary"],
    queryFn: () => apiClient.listJobs({ limit: 50, offset: 0 }),
    enabled: isUnlocked,
    refetchInterval: 5000,
  });

  const costsQuery = useQuery({
    queryKey: ["ledger", "costs", "topbar"],
    queryFn: () => apiClient.getCostSummary({ limit: 20, offset: 0 }),
    enabled: isUnlocked,
    staleTime: 10_000,
  });

  const metaStateQuery = useQuery({
    queryKey: ["meta", "state"],
    queryFn: () => apiClient.getMetaState(),
    enabled: isUnlocked,
    staleTime: 10_000,
  });

  const jobs = jobsQuery.data?.items ?? [];
  const activeJobs = jobs.filter((j) => j.status === "queued" || j.status === "running");
  const trackALockJob = activeJobs.find((j) => j.track_id === "track_a");
  const trackBLockJob = activeJobs.find((j) => j.track_id === "track_b");

  const todayCost = costsQuery.data?.today_cost_usd ?? 0;
  const dailyCap = costsQuery.data?.daily_budget_usd ?? 10;
  const costRatio = dailyCap > 0 ? Math.min(1, todayCost / dailyCap) : 0;

  const activeNav = NAV_ITEMS.find((item) => item.id === activeRoute);

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      {/* Left Collapsible Sidebar (224px / 64px) */}
      <aside
        data-testid="app-sidebar"
        className="flex shrink-0 flex-col border-r border-[var(--border-subtle)] bg-[var(--bg-surface-1)] transition-all duration-150"
        style={{ width: collapsed ? "64px" : "224px" }}
      >
        <div className="flex h-[52px] items-center justify-between border-b border-[var(--border-subtle)] px-3">
          {!collapsed ? (
            <div className="min-w-0">
              <div className="truncate text-xs font-bold tracking-wider uppercase text-[var(--accent-track-a)]">
                RSI Observatory
              </div>
              <div className="truncate font-mono-tech text-[10px] text-[var(--text-muted)]">
                Dual-Track L4
              </div>
            </div>
          ) : null}
          <button
            type="button"
            data-testid="sidebar-toggle"
            aria-label={collapsed ? "Expand Sidebar" : "Collapse Sidebar"}
            onClick={() => setCollapsed((prev) => !prev)}
            className="rounded p-1.5 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
          >
            {collapsed ? (
              <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
            ) : (
              <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </div>

        <nav aria-label="Primary Observatory Navigation" className="flex-1 space-y-1 p-2">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = item.id === activeRoute;
            return (
              <button
                key={item.id}
                type="button"
                data-testid={`nav-${item.id}`}
                aria-label={`Navigate to ${item.label}`}
                aria-current={isActive ? "page" : undefined}
                onClick={() => onNavigate(item.id)}
                className={clsx(
                  "flex w-full items-center justify-between rounded-md px-2.5 py-2 text-xs font-medium transition",
                  isActive
                    ? "bg-[var(--bg-surface-3)] text-[var(--text-primary)]"
                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)] hover:text-[var(--text-primary)]"
                )}
              >
                <span className="flex items-center gap-2.5 overflow-hidden">
                  <Icon
                    className={clsx(
                      "h-4 w-4 shrink-0",
                      isActive ? "text-[var(--accent-track-a)]" : "text-[var(--text-muted)]"
                    )}
                  />
                  {!collapsed ? <span className="truncate">{item.label}</span> : null}
                </span>
                {item.id === "jobs" && activeJobs.length > 0 ? (
                  <span
                    data-testid="nav-jobs-badge"
                    className="rounded-full bg-[var(--accent-cooldown)] px-1.5 py-0.5 font-mono-tech text-[10px] font-bold text-white"
                  >
                    {activeJobs.length}
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>
      </aside>

      {/* Center + Bottom Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top 52px Telemetry Bar */}
        <header className="flex h-[52px] shrink-0 items-center justify-between gap-3 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4">
          <div className="flex min-w-0 items-center gap-3">
            <span
              data-testid="topbar-breadcrumb"
              className="truncate text-sm font-semibold text-[var(--text-primary)]"
            >
              {activeNav?.label ?? "Overview"}
            </span>

            {/* eval_readonly shield badge + manual re-verify */}
            <div className="flex items-center gap-1.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 py-1 text-[11px]">
              {manifestStatus === "verified" ? (
                <ShieldCheck className="h-3.5 w-3.5 text-[var(--accent-valid)]" aria-hidden="true" />
              ) : (
                <ShieldAlert className="h-3.5 w-3.5 text-[var(--accent-danger)]" aria-hidden="true" />
              )}
              <span data-testid="manifest-shield-badge" className="font-mono-tech">
                eval_readonly: {manifestStatus.toUpperCase()}
              </span>
              <button
                type="button"
                data-testid="btn-reverify-manifest"
                aria-label="Manually Re-verify eval_readonly Manifest"
                onClick={() => void reverifyManifest()}
                className="ml-1 rounded p-0.5 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
              >
                <RefreshCw
                  className={clsx("h-3 w-3", manifestStatus === "checking" && "animate-spin")}
                  aria-hidden="true"
                />
              </button>
            </div>

            {/* Dual-track lock pills */}
            <div className="hidden items-center gap-1.5 lg:flex">
              <StatusBadge
                testId="lock-pill-track_a"
                value={`track_a: ${trackALockJob ? "LOCKED" : (metaStateQuery.data?.states.track_a?.status ?? "IDLE")}`}
                variant={trackALockJob ? "danger" : "track_a"}
              />
              <StatusBadge
                testId="lock-pill-track_b"
                value={`track_b: ${trackBLockJob ? "LOCKED" : (metaStateQuery.data?.states.track_b?.status ?? "IDLE")}`}
                variant={trackBLockJob ? "danger" : "track_b"}
              />
            </div>
          </div>

          <div className="flex items-center gap-3">
            {/* UTC Cost Progress Bar */}
            <div
              data-testid="topbar-cost-progress"
              className="hidden items-center gap-2 sm:flex"
              aria-label="UTC Daily API Cost Budget"
            >
              <div className="text-right font-mono-tech text-[11px]">
                <span className="text-[var(--text-secondary)]">UTC </span>
                <span className="font-semibold text-[var(--text-primary)]">
                  ${todayCost.toFixed(4)}
                </span>
                <span className="text-[var(--text-muted)]"> / ${dailyCap.toFixed(2)}</span>
              </div>
              <div className="h-2 w-20 overflow-hidden rounded-full bg-[var(--bg-surface-3)]">
                <div
                  className={clsx(
                    "h-full transition-all",
                    costRatio > 0.85 ? "bg-[var(--accent-danger)]" : "bg-[var(--accent-valid)]"
                  )}
                  style={{ width: `${Math.round(costRatio * 100)}%` }}
                />
              </div>
            </div>

            <button
              type="button"
              data-testid="btn-theme-toggle"
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              onClick={toggleTheme}
              className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1.5 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4" aria-hidden="true" />
              )}
            </button>

            <button
              type="button"
              data-testid="btn-lock-session"
              aria-label="Clear Credentials and Lock Console"
              onClick={() => {
                clearAllStreams();
                lockSession();
              }}
              className="inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:border-[var(--accent-danger)]/50 hover:text-[var(--accent-danger)]"
            >
              <Lock className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Lock</span>
            </button>
          </div>
        </header>

        {/* Main Scrollable Content */}
        <main className="min-h-0 flex-1 overflow-y-auto p-4 md:p-6">{children}</main>

        {/* Bottom Global SSE Drawer */}
        <SseDrawer
          onOpenJobsPage={(jobId) => onNavigate("jobs", jobId ? { jobId } : undefined)}
        />
      </div>
    </div>
  );
}
