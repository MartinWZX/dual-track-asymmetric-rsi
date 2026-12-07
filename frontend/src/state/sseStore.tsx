import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  SSE_RING_BUFFER_CAP,
  appendToRingBuffer,
  connectJobSseStream,
  getStoredLastSeq,
  type JobStreamEntry,
  type SseTransportMode,
} from "../api/sse";
import { useAuth } from "./auth";

const ACTIVE_JOB_SESSION_KEY = "rsi_active_job_id";

export type StreamConnectionStatus = "idle" | "connecting" | "streaming" | "closed" | "error";

export interface SseContextValue {
  activeJobId: string | null;
  isDrawerOpen: boolean;
  setDrawerOpen: (open: boolean) => void;
  transportMode: SseTransportMode;
  setTransportMode: (mode: SseTransportMode) => void;
  connectionStatus: StreamConnectionStatus;
  streamError: string | null;
  entriesByJob: Record<string, JobStreamEntry[]>;
  lastSeqByJob: Record<string, number>;
  openJobStream: (jobId: string, options?: { expandDrawer?: boolean }) => void;
  reconnectActiveStream: () => void;
  stopStream: () => void;
  clearAllStreams: () => void;
}

const SseContext = createContext<SseContextValue | null>(null);

function readActiveJobFromSession(): string | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    const val = window.sessionStorage.getItem(ACTIVE_JOB_SESSION_KEY);
    return val && val.trim() ? val.trim() : null;
  } catch {
    return null;
  }
}

function writeActiveJobToSession(jobId: string | null): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    if (jobId) {
      window.sessionStorage.setItem(ACTIVE_JOB_SESSION_KEY, jobId);
    } else {
      window.sessionStorage.removeItem(ACTIVE_JOB_SESSION_KEY);
    }
  } catch {
    // ignore
  }
}

export function SseProvider({
  children,
  fetchImpl,
}: {
  children: React.ReactNode;
  fetchImpl?: typeof fetch;
}): React.JSX.Element {
  const { token, isUnlocked, apiClient } = useAuth();
  const queryClient = useQueryClient();

  const [activeJobId, setActiveJobId] = useState<string | null>(() => readActiveJobFromSession());
  const [isDrawerOpen, setDrawerOpen] = useState<boolean>(() => Boolean(readActiveJobFromSession()));
  const [transportMode, setTransportMode] = useState<SseTransportMode>("bearer");
  const [connectionStatus, setConnectionStatus] = useState<StreamConnectionStatus>("idle");
  const [streamError, setStreamError] = useState<string | null>(null);
  const [entriesByJob, setEntriesByJob] = useState<Record<string, JobStreamEntry[]>>({});
  const [lastSeqByJob, setLastSeqByJob] = useState<Record<string, number>>({});
  const [connectGeneration, setConnectGeneration] = useState<number>(0);

  const abortRef = useRef<AbortController | null>(null);

  const invalidateDomainCaches = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    void queryClient.invalidateQueries({ queryKey: ["tracks"] });
    void queryClient.invalidateQueries({ queryKey: ["ledger"] });
    void queryClient.invalidateQueries({ queryKey: ["meta"] });
    void queryClient.invalidateQueries({ queryKey: ["knowledge"] });
  }, [queryClient]);

  const stopStream = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setConnectionStatus("closed");
  }, []);

  const clearAllStreams = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setActiveJobId(null);
    writeActiveJobToSession(null);
    setDrawerOpen(false);
    setConnectionStatus("idle");
    setStreamError(null);
    setEntriesByJob({});
    setLastSeqByJob({});
  }, []);

  // Clear local stream state when session locks
  useEffect(() => {
    if (!isUnlocked) {
      if (abortRef.current) {
        abortRef.current.abort();
        abortRef.current = null;
      }
      setConnectionStatus("idle");
    }
  }, [isUnlocked]);

  useEffect(() => {
    if (!isUnlocked || !token || !activeJobId) {
      return;
    }

    if (abortRef.current) {
      abortRef.current.abort();
    }
    const controller = new AbortController();
    abortRef.current = controller;
    setStreamError(null);

    const initialSeq = lastSeqByJob[activeJobId] ?? getStoredLastSeq(activeJobId);

    void connectJobSseStream({
      jobId: activeJobId,
      token,
      mode: transportMode,
      apiClient,
      ...(fetchImpl ? { fetchImpl } : {}),
      signal: controller.signal,
      initialAfterSeq: initialSeq,
      onStatusChange: (status) => {
        if (!controller.signal.aborted) {
          setConnectionStatus(status);
        }
      },
      onSeqUpdate: (seq) => {
        setLastSeqByJob((prev) => ({
          ...prev,
          [activeJobId]: Math.max(prev[activeJobId] ?? 0, seq),
        }));
      },
      onEntry: (entry) => {
        setEntriesByJob((prev) => {
          const existing = prev[activeJobId] ?? [];
          if (entry.seq !== null && existing.some((item) => item.seq === entry.seq)) {
            return prev;
          }
          return {
            ...prev,
            [activeJobId]: appendToRingBuffer(existing, entry, SSE_RING_BUFFER_CAP),
          };
        });
      },
      onTerminal: () => {
        invalidateDomainCaches();
      },
      onError: (err) => {
        if (!controller.signal.aborted) {
          setStreamError(err.message);
        }
      },
    });

    return () => {
      controller.abort();
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeJobId, isUnlocked, token, transportMode, connectGeneration, apiClient, fetchImpl]);

  const openJobStream = useCallback((jobId: string, options?: { expandDrawer?: boolean }) => {
    setActiveJobId(jobId);
    writeActiveJobToSession(jobId);
    if (options?.expandDrawer !== false) {
      setDrawerOpen(true);
    }
    setConnectGeneration((g) => g + 1);
  }, []);

  const reconnectActiveStream = useCallback(() => {
    if (!activeJobId) {
      return;
    }
    setConnectGeneration((g) => g + 1);
  }, [activeJobId]);

  const value = useMemo<SseContextValue>(
    () => ({
      activeJobId,
      isDrawerOpen,
      setDrawerOpen,
      transportMode,
      setTransportMode,
      connectionStatus,
      streamError,
      entriesByJob,
      lastSeqByJob,
      openJobStream,
      reconnectActiveStream,
      stopStream,
      clearAllStreams,
    }),
    [
      activeJobId,
      isDrawerOpen,
      transportMode,
      connectionStatus,
      streamError,
      entriesByJob,
      lastSeqByJob,
      openJobStream,
      reconnectActiveStream,
      stopStream,
      clearAllStreams,
    ]
  );

  return <SseContext.Provider value={value}>{children}</SseContext.Provider>;
}

export function useSse(): SseContextValue {
  const ctx = useContext(SseContext);
  if (!ctx) {
    throw new Error("useSse must be used inside SseProvider");
  }
  return ctx;
}
