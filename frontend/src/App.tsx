import React, { Component, useCallback, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { KeyRound, ShieldAlert, X } from "lucide-react";
import { isNonRetryableApiError, type RsiApiClient } from "./api/client";
import { AppShell, type AppRoute } from "./components/AppShell";
import { JobsStreamPage } from "./pages/JobsStreamPage";
import { KnowledgePage } from "./pages/KnowledgePage";
import { MetaHarnessPage } from "./pages/MetaHarnessPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ParetoLedgerPage } from "./pages/ParetoLedgerPage";
import { TracksStudioPage } from "./pages/TracksStudioPage";
import { AuthProvider, useAuth } from "./state/auth";
import { LocaleProvider, useLocale } from "./state/i18n";
import { SseProvider } from "./state/sseStore";

export function createObservatoryQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: (failureCount, error) => {
          if (isNonRetryableApiError(error)) {
            return false;
          }
          return failureCount < 1;
        },
        refetchOnWindowFocus: false,
      },
      mutations: {
        retry: false,
      },
    },
  });
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

export class AppErrorBoundary extends Component<
  { children: React.ReactNode },
  ErrorBoundaryState
> {
  public override state: ErrorBoundaryState = { hasError: false, message: "" };

  public static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      message: error.message || "Unexpected rendering error",
    };
  }

  public override render(): React.ReactNode {
    if (this.state.hasError) {
      return (
        <div
          data-testid="app-error-boundary"
          role="alert"
          className="app-canvas flex h-screen w-screen items-center justify-center p-6 text-[var(--text-primary)]"
        >
          <div className="surface-card max-w-md space-y-3 p-6">
            <div className="flex items-center gap-2 text-[var(--accent-danger)]">
              <ShieldAlert className="h-5 w-5" aria-hidden="true" />
              <h1 className="text-base font-bold">Observatory UI Recovery</h1>
            </div>
            <p className="font-mono-tech text-xs text-[var(--text-secondary)]">
              {this.state.message}
            </p>
            <button
              type="button"
              data-testid="btn-error-boundary-reset"
              onClick={() => this.setState({ hasError: false, message: "" })}
              className="btn-primary-soft px-4 py-1.5 text-xs font-semibold"
            >
              Reset View
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

function TokenUnlockPanel(): React.JSX.Element | null {
  const {
    authRequired,
    authPromptOpen,
    authErrorMessage,
    isVerifyingSession,
    unlockWithToken,
    closeAuthPrompt,
  } = useAuth();
  const { t } = useLocale();
  const [tokenInput, setTokenInput] = useState("");
  const [rememberInSession, setRememberInSession] = useState(true);
  const [submitErr, setSubmitErr] = useState<string | null>(null);

  if (!authRequired && !authPromptOpen) {
    return null;
  }

  const displayedError = submitErr ?? authErrorMessage;

  return (
    <div
      data-testid="auth-token-unlock-panel"
      role="dialog"
      aria-modal="true"
      aria-label={t("API Bearer Token Unlock", "API Bearer Token 解锁")}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/55 p-4 backdrop-blur-xs"
    >
      <div className="surface-card w-full max-w-md space-y-4 p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2 text-[var(--accent-track-a)]">
            <KeyRound className="h-5 w-5 shrink-0" aria-hidden="true" />
            <h2 className="text-base font-bold text-[var(--text-primary)]">
              {t("API Bearer Token Required", "需要 API Bearer Token 认证")}
            </h2>
          </div>
          {!authRequired ? (
            <button
              type="button"
              data-testid="btn-auth-panel-close"
              aria-label="Close Token Unlock Panel"
              onClick={closeAuthPrompt}
              className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          ) : null}
        </div>

        <p className="text-xs text-[var(--text-secondary)]">
          {t(
            "Enter the RSI_API_TOKEN configured on the backend server to unlock observatory API access.",
            "请输入后端配置的 RSI_API_TOKEN 以解锁控制台 API 访问。"
          )}
        </p>

        {displayedError ? (
          <div
            data-testid="auth-unlock-error"
            role="alert"
            className="rounded-xl border px-3 py-2 font-mono-tech text-xs text-[var(--accent-danger)]"
            style={{
              backgroundColor: "var(--pastel-rose-bg)",
              borderColor: "var(--pastel-rose-border)",
            }}
          >
            {displayedError}
          </div>
        ) : null}

        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            setSubmitErr(null);
            void unlockWithToken(tokenInput, rememberInSession)
              .then(() => setTokenInput(""))
              .catch((err) => {
                setSubmitErr(err instanceof Error ? err.message : "Failed to verify token");
              });
          }}
        >
          <div>
            <label
              htmlFor="auth-token-input"
              className="mb-1 block text-xs font-medium text-[var(--text-primary)]"
            >
              {t("Bearer Token", "访问令牌 (Bearer Token)")}
            </label>
            <input
              id="auth-token-input"
              data-testid="auth-token-input"
              type="password"
              autoComplete="off"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder="RSI_API_TOKEN..."
              className="ui-input w-full px-3 py-2 font-mono-tech text-sm"
            />
          </div>

          <label className="flex cursor-pointer items-center gap-2 text-xs text-[var(--text-secondary)]">
            <input
              type="checkbox"
              data-testid="auth-remember-session"
              checked={rememberInSession}
              onChange={(e) => setRememberInSession(e.target.checked)}
              className="h-3.5 w-3.5 accent-[#2563eb]"
            />
            <span>{t("Remember in current browser session", "在当前浏览器会话中记住令牌")}</span>
          </label>

          <div className="flex justify-end gap-2 pt-1">
            {!authRequired ? (
              <button
                type="button"
                onClick={closeAuthPrompt}
                className="btn-secondary-soft px-3.5 py-1.5 text-xs font-medium"
              >
                {t("Cancel", "取消")}
              </button>
            ) : null}
            <button
              type="submit"
              data-testid="btn-auth-unlock-submit"
              disabled={!tokenInput.trim() || isVerifyingSession}
              className="btn-primary-soft px-4 py-1.5 text-xs font-semibold"
            >
              {isVerifyingSession ? t("Verifying...", "验证中...") : t("Unlock", "解锁")}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function ConsoleWorkspace(): React.JSX.Element {
  const [route, setRoute] = useState<AppRoute>("overview");
  const [focusedJobId, setFocusedJobId] = useState<string | null>(null);

  const handleNavigate = useCallback(
    (nextRoute: AppRoute, options?: { jobId?: string }) => {
      setRoute(nextRoute);
      if (options?.jobId) {
        setFocusedJobId(options.jobId);
      } else {
        setFocusedJobId(null);
      }
    },
    []
  );

  return (
    <>
      <AppShell activeRoute={route} onNavigate={handleNavigate}>
        {route === "overview" ? <OverviewPage onNavigate={handleNavigate} /> : null}
        {route === "tracks" ? <TracksStudioPage onNavigate={handleNavigate} /> : null}
        {route === "pareto" ? <ParetoLedgerPage /> : null}
        {route === "meta" ? <MetaHarnessPage /> : null}
        {route === "knowledge" ? <KnowledgePage /> : null}
        {route === "jobs" ? <JobsStreamPage initialSelectedJobId={focusedJobId} /> : null}
      </AppShell>
      <TokenUnlockPanel />
    </>
  );
}

export function App({
  queryClient,
  initialClientFactory,
  sseFetchImpl,
}: {
  queryClient?: QueryClient;
  initialClientFactory?: (getToken: () => string | null) => RsiApiClient;
  sseFetchImpl?: typeof fetch;
}): React.JSX.Element {
  const [client] = useState<QueryClient>(() => queryClient ?? createObservatoryQueryClient());

  return (
    <AppErrorBoundary>
      <QueryClientProvider client={client}>
        <LocaleProvider>
          <AuthProvider initialClientFactory={initialClientFactory}>
            <SseProvider fetchImpl={sseFetchImpl}>
              <ConsoleWorkspace />
            </SseProvider>
          </AuthProvider>
        </LocaleProvider>
      </QueryClientProvider>
    </AppErrorBoundary>
  );
}

export default App;
