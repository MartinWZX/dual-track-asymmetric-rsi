import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { KeyRound, Lock, ShieldCheck } from "lucide-react";
import { useAuth } from "../state/auth";
import { ErrorBanner, StatusBadge } from "./UiPrimitives";

export function AuthModal(): React.JSX.Element {
  const { apiClient, unlockWithToken, isVerifyingSession } = useAuth();
  const [candidateToken, setCandidateToken] = useState("");
  const [rememberSession, setRememberSession] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);

  const healthQuery = useQuery({
    queryKey: ["system", "health"],
    queryFn: () => apiClient.getHealth(),
    retry: false,
    staleTime: 10_000,
  });

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setSubmitError(null);
    setSubmitting(true);
    try {
      await unlockWithToken(candidateToken, rememberSession);
      setCandidateToken("");
    } catch (err) {
      setSubmitError(err);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      data-testid="auth-modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs"
    >
      <div className="surface-card w-full max-w-md p-6 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-md border border-[var(--accent-track-a)]/40 bg-[var(--accent-track-a)]/10 text-[var(--accent-track-a)]">
              <Lock className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <h1 id="auth-modal-title" className="text-base font-semibold text-[var(--text-primary)]">
                Dual-Track RSI Observatory
              </h1>
              <p className="text-xs text-[var(--text-secondary)]">
                Control Plane Authentication Required
              </p>
            </div>
          </div>
          {healthQuery.data ? (
            <StatusBadge
              value={healthQuery.data.status === "ok" ? "GATEWAY OK" : "DEGRADED"}
              variant={healthQuery.data.status === "ok" ? "valid" : "danger"}
            />
          ) : null}
        </div>

        <div className="surface-inset mb-4 space-y-1.5 p-3 text-xs text-[var(--text-secondary)]">
          <div className="flex items-center justify-between">
            <span>Liveness Probe</span>
            <span className="font-mono-tech text-[var(--text-primary)]">
              {healthQuery.isLoading
                ? "Checking..."
                : healthQuery.data
                  ? `${healthQuery.data.runtime_profile} · ${healthQuery.data.sandbox_mode}`
                  : "Unavailable"}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span>Auth Enforcement</span>
            <span className="font-mono-tech text-[var(--text-primary)]">
              {healthQuery.data ? (healthQuery.data.auth_enabled ? "Bearer Active" : "Fail-Closed") : "—"}
            </span>
          </div>
        </div>

        {isVerifyingSession ? (
          <div className="mb-4 text-xs text-[var(--text-secondary)]">
            Verifying existing session against <code className="font-mono-tech">/api/v1/config</code>...
          </div>
        ) : null}

        {submitError ? (
          <div className="mb-4">
            <ErrorBanner error={submitError} title="Authentication Rejected" />
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label
              htmlFor="auth-token-input"
              className="mb-1.5 block text-xs font-medium text-[var(--text-secondary)]"
            >
              Bearer API Token (<code className="font-mono-tech">RSI_API_TOKEN</code>)
            </label>
            <div className="relative">
              <KeyRound
                className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-[var(--text-muted)]"
                aria-hidden="true"
              />
              <input
                id="auth-token-input"
                data-testid="auth-token-input"
                aria-label="Bearer API Token"
                type="password"
                autoComplete="off"
                required
                value={candidateToken}
                onChange={(e) => setCandidateToken(e.target.value)}
                placeholder="Enter control-plane Bearer token"
                className="w-full rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface-2)] py-2 pr-3 pl-9 font-mono-tech text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
              />
            </div>
          </div>

          <label className="flex cursor-pointer items-center gap-2 text-xs text-[var(--text-secondary)]">
            <input
              type="checkbox"
              data-testid="auth-remember-session"
              aria-label="Keep token in sessionStorage for page reload"
              checked={rememberSession}
              onChange={(e) => setRememberSession(e.target.checked)}
              className="h-3.5 w-3.5 accent-[#38BDF8]"
            />
            <span>Persist in tab-scoped sessionStorage across F5 reload</span>
          </label>

          <button
            type="submit"
            data-testid="auth-submit-btn"
            aria-label="Verify Token and Unlock Observatory"
            disabled={submitting || !candidateToken.trim()}
            className="flex w-full items-center justify-center gap-2 rounded-md bg-[#38BDF8] px-4 py-2 text-sm font-semibold text-[#090B10] transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            <span>{submitting ? "Verifying /api/v1/config..." : "Verify & Unlock Console"}</span>
          </button>
        </form>
      </div>
    </div>
  );
}
