import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { createRsiApiClient, type RsiApiClient } from "../api/client";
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
  isVerifyingSession: boolean;
  theme: ThemeMode;
  toggleTheme: () => void;
  apiClient: RsiApiClient;
  manifestStatus: ManifestShieldStatus;
  manifestResult: ManifestVerifyResponse | null;
  manifestError: string | null;
  reverifyManifest: () => Promise<void>;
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
  tokenRef.current = token;

  const [isUnlocked, setIsUnlocked] = useState<boolean>(false);
  const [isVerifyingSession, setIsVerifyingSession] = useState<boolean>(() => Boolean(token));
  const [theme, setTheme] = useState<ThemeMode>(() => {
    const saved = readSessionValue(THEME_SESSION_KEY);
    return saved === "light" ? "light" : "dark";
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

  const reverifyManifest = useCallback(async () => {
    if (!tokenRef.current) {
      return;
    }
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
      setManifestStatus("unverified");
      setManifestError(err instanceof Error ? err.message : "Manifest verification failed");
    }
  }, [apiClient]);

  // Resume session on F5 if sessionStorage already holds a token, verifying GET /api/v1/config === 200
  useEffect(() => {
    let active = true;
    const stored = tokenRef.current;
    if (!stored) {
      setIsVerifyingSession(false);
      setIsUnlocked(false);
      return () => {
        active = false;
      };
    }

    setIsVerifyingSession(true);
    apiClient
      .getConfig()
      .then((cfg) => {
        if (!active) {
          return;
        }
        queryClient.setQueryData(["system", "config"], cfg);
        setIsUnlocked(true);
        setIsVerifyingSession(false);
        void reverifyManifest();
      })
      .catch(() => {
        if (!active) {
          return;
        }
        tokenRef.current = null;
        setToken(null);
        removeSessionValue(TOKEN_SESSION_KEY);
        setIsUnlocked(false);
        setIsVerifyingSession(false);
      });

    return () => {
      active = false;
    };
  }, [apiClient, queryClient, reverifyManifest]);

  const unlockWithToken = useCallback(
    async (candidateToken: string, rememberInSession = true): Promise<SystemConfigSummaryResponse> => {
      const cleaned = candidateToken.trim();
      if (!cleaned) {
        throw new Error("Bearer token must not be empty");
      }

      const prevToken = tokenRef.current;
      tokenRef.current = cleaned;
      try {
        const cfg = await apiClient.getConfig();
        setToken(cleaned);
        if (rememberInSession) {
          writeSessionValue(TOKEN_SESSION_KEY, cleaned);
        } else {
          removeSessionValue(TOKEN_SESSION_KEY);
        }
        queryClient.setQueryData(["system", "config"], cfg);
        setIsUnlocked(true);
        void reverifyManifest();
        return cfg;
      } catch (err) {
        tokenRef.current = prevToken;
        throw err;
      }
    },
    [apiClient, queryClient, reverifyManifest]
  );

  const lockSession = useCallback(() => {
    tokenRef.current = null;
    setToken(null);
    setIsUnlocked(false);
    setManifestStatus("idle");
    setManifestResult(null);
    setManifestError(null);
    removeSessionValue(TOKEN_SESSION_KEY);
    removeSessionValue(ACTIVE_JOB_SESSION_KEY);
    queryClient.clear();
  }, [queryClient]);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      token,
      isUnlocked,
      isVerifyingSession,
      theme,
      toggleTheme,
      apiClient,
      manifestStatus,
      manifestResult,
      manifestError,
      reverifyManifest,
      unlockWithToken,
      lockSession,
    }),
    [
      token,
      isUnlocked,
      isVerifyingSession,
      theme,
      toggleTheme,
      apiClient,
      manifestStatus,
      manifestResult,
      manifestError,
      reverifyManifest,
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
