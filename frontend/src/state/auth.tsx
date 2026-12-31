import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { RsiApiClientError, createRsiApiClient, type RsiApiClient } from "../api/client";
import type { ManifestVerifyResponse, SystemConfigSummaryResponse } from "../api/types";

const TOKEN_SESSION_KEY = "rsi_api_token";
const THEME_SESSION_KEY = "rsi_ui_theme";
const ACTIVE_JOB_SESSION_KEY = "rsi_active_job_id";

export type ThemeMode = "dark" | "light";
export type ManifestShieldStatus = "idle" | "checking" | "verified" | "unverified";

function readSessionValue(key: string): string | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    return window.sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeSessionValue(key: string, value: string): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.sessionStorage.setItem(key, value);
  } catch {
    // ignore storage errors
  }
}

function removeSessionValue(key: string): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.sessionStorage.removeItem(key);
  } catch {
    // ignore storage errors
  }
}

export interface AuthContextValue {
  token: string | null;
  isUnlocked: boolean;
  authRequired: boolean;
  authPromptOpen: boolean;
  authErrorMessage: string | null;
  isVerifyingSession: boolean;
  theme: ThemeMode;
  toggleTheme: () => void;
  apiClient: RsiApiClient;
  manifestStatus: ManifestShieldStatus;
  manifestResult: ManifestVerifyResponse | null;
  manifestError: string | null;
  reverifyManifest: () => Promise<void>;
  requireAuth: (message?: string) => void;
  openAuthPrompt: () => void;
  closeAuthPrompt: () => void;
  unlockWithToken: (candidateToken: string, rememberInSession?: boolean) => Promise<SystemConfigSummaryResponse>;
  lockSession: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({
  children,
  initialClientFactory,
}: {
  children: React.ReactNode;
  initialClientFactory?: (getToken: () => string | null) => RsiApiClient;
}): React.JSX.Element {
  const queryClient = useQueryClient();

  const [token, setToken] = useState<string | null>(() => {
    const stored = readSessionValue(TOKEN_SESSION_KEY);
    return stored && stored.trim() ? stored.trim() : null;
  });
  const tokenRef = useRef<string | null>(token);

  const [isUnlocked, setIsUnlocked] = useState<boolean>(true);
  const [authRequired, setAuthRequired] = useState<boolean>(false);
  const [authPromptOpen, setAuthPromptOpen] = useState<boolean>(false);
  const [authErrorMessage, setAuthErrorMessage] = useState<string | null>(null);
  const [isVerifyingSession, setIsVerifyingSession] = useState<boolean>(false);
  const [serverAuthEnabled, setServerAuthEnabled] = useState<boolean | null>(null);
  const [theme, setTheme] = useState<ThemeMode>(() => {
    const saved = readSessionValue(THEME_SESSION_KEY);
    return saved === "dark" ? "dark" : "light";
  });

  const [manifestStatus, setManifestStatus] = useState<ManifestShieldStatus>("idle");
  const [manifestResult, setManifestResult] = useState<ManifestVerifyResponse | null>(null);
  const [manifestError, setManifestError] = useState<string | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    writeSessionValue(THEME_SESSION_KEY, theme);
  }, [theme]);

  const apiClient = useMemo<RsiApiClient>(() => {
    const getToken = (): string | null => tokenRef.current;
    if (initialClientFactory) {
      return initialClientFactory(getToken);
    }
    return createRsiApiClient({ getToken });
  }, [initialClientFactory]);

  const requireAuth = useCallback((message?: string) => {
    setAuthRequired(true);
    setAuthPromptOpen(true);
    setIsUnlocked(false);
    setAuthErrorMessage(message ?? "Bearer token authentication is required.");
  }, []);

  const openAuthPrompt = useCallback(() => {
    setAuthErrorMessage(null);
    setAuthPromptOpen(true);
  }, []);

  const closeAuthPrompt = useCallback(() => {
    if (!authRequired) {
      setAuthPromptOpen(false);
      setAuthErrorMessage(null);
    }
  }, [authRequired]);

  useEffect(() => {
    const unsubQuery = queryClient.getQueryCache().subscribe((event) => {
      if (
        event.type === "updated" &&
        event.action.type === "error" &&
        event.query.state.error instanceof RsiApiClientError &&
        event.query.state.error.status === 401
      ) {
        requireAuth(event.query.state.error.message);
      }
    });
    const unsubMutation = queryClient.getMutationCache().subscribe((event) => {
      if (
        event.type === "updated" &&
        event.action.type === "error" &&
        event.mutation.state.error instanceof RsiApiClientError &&
        event.mutation.state.error.status === 401
      ) {
        requireAuth(event.mutation.state.error.message);
      }
    });
    return () => {
      unsubQuery();
      unsubMutation();
    };
  }, [queryClient, requireAuth]);

  const reverifyManifest = useCallback(async () => {
    setManifestStatus("checking");
    setManifestError(null);
    try {
      const result = await apiClient.verifyManifest(true);
      setManifestResult(result);
      setManifestStatus(result.verified ? "verified" : "unverified");
      if (!result.verified && result.error_message) {
        setManifestError(result.error_message);
      }
    } catch (err) {
      if (err instanceof RsiApiClientError && err.status === 401) {
        setManifestStatus("unverified");
        setManifestError(err.message);
        requireAuth(err.message);
        return;
      }
      setManifestStatus("unverified");
      setManifestError(err instanceof Error ? err.message : "Manifest verification failed");
    }
  }, [apiClient, requireAuth]);

  // Direct local access: enter workspace immediately, probe auth posture, and verify read-only manifest
  useEffect(() => {
    let active = true;
    void apiClient
      .getHealth()
      .then((health) => {
        if (active) {
          setServerAuthEnabled(health.auth_enabled);
        }
      })
      .catch(() => {
        // Ignore transient health probe errors; protected routes handle 401 authoritatively
      });
    void reverifyManifest();
    return () => {
      active = false;
    };
  }, [apiClient, reverifyManifest]);

  const unlockWithToken = useCallback(
    async (candidateToken: string, rememberInSession = true): Promise<SystemConfigSummaryResponse> => {
      const cleaned = candidateToken.trim();
      if (!cleaned) {
        throw new Error("Bearer token must not be empty");
      }

      const prevToken = tokenRef.current;
      tokenRef.current = cleaned;
      setIsVerifyingSession(true);
      setAuthErrorMessage(null);
      try {
        const cfg = await apiClient.getConfig();
        setToken(cleaned);
        if (rememberInSession) {
          writeSessionValue(TOKEN_SESSION_KEY, cleaned);
        } else {
          removeSessionValue(TOKEN_SESSION_KEY);
        }
        queryClient.setQueryData(["system", "config"], cfg);
        setAuthRequired(false);
        setAuthPromptOpen(false);
        setIsUnlocked(true);
        void queryClient.resetQueries();
        void reverifyManifest();
        return cfg;
      } catch (err) {
        tokenRef.current = prevToken;
        setAuthErrorMessage(err instanceof Error ? err.message : "Authentication failed");
        throw err;
      } finally {
        setIsVerifyingSession(false);
      }
    },
    [apiClient, queryClient, reverifyManifest]
  );

  const lockSession = useCallback(() => {
    tokenRef.current = null;
    setToken(null);
    setIsVerifyingSession(false);
    setAuthErrorMessage(null);
    removeSessionValue(TOKEN_SESSION_KEY);
    removeSessionValue(ACTIVE_JOB_SESSION_KEY);
    queryClient.clear();
    if (serverAuthEnabled === false) {
      setIsUnlocked(true);
      setAuthRequired(false);
      setAuthPromptOpen(false);
      void reverifyManifest();
      return;
    }
    setIsUnlocked(false);
    setAuthRequired(true);
    setAuthPromptOpen(true);
  }, [queryClient, reverifyManifest, serverAuthEnabled]);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      token,
      isUnlocked,
      authRequired,
      authPromptOpen,
      authErrorMessage,
      isVerifyingSession,
      theme,
      toggleTheme,
      apiClient,
      manifestStatus,
      manifestResult,
      manifestError,
      reverifyManifest,
      requireAuth,
      openAuthPrompt,
      closeAuthPrompt,
      unlockWithToken,
      lockSession,
    }),
    [
      token,
      isUnlocked,
      authRequired,
      authPromptOpen,
      authErrorMessage,
      isVerifyingSession,
      theme,
      toggleTheme,
      apiClient,
      manifestStatus,
      manifestResult,
      manifestError,
      reverifyManifest,
      requireAuth,
      openAuthPrompt,
      closeAuthPrompt,
      unlockWithToken,
      lockSession,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
