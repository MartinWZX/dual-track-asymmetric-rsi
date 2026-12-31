import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { RsiApiClientError } from "../api/client";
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
const ENTRIES_STORAGE_PREFIX = "rsi_sse_entries_";
const SESSION_ENTRIES_CAP = 500;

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

function readEntriesFromSession(jobId: string | null): Record<string, JobStreamEntry[]> {
  if (typeof window === "undefined" || !jobId) {
    return {};
  }
  try {
    const raw = window.sessionStorage.getItem(`${ENTRIES_STORAGE_PREFIX}${jobId}`);
    if (!raw) {
      return {};
    }
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) {
      return {};
    }
    const valid = parsed.filter(
      (item): item is JobStreamEntry =>
        typeof item === "object" &&
        item !== null &&
        typeof (item as JobStreamEntry).key === "string" &&
        typeof (item as JobStreamEntry).eventType === "string"
    );
    return valid.length > 0 ? { [jobId]: valid } : {};
  } catch {
    return {};
  }
}

function writeEntriesToSession(jobId: string, entries: JobStreamEntry[]): void {
  if (typeof window === "undefined" || !jobId) {
    return;
  }
  try {
    const bounded =
      entries.length > SESSION_ENTRIES_CAP
        ? entries.slice(entries.length - SESSION_ENTRIES_CAP)
        : entries;
    window.sessionStorage.setItem(`${ENTRIES_STORAGE_PREFIX}${jobId}`, JSON.stringify(bounded));
  } catch {
    // ignore storage quota errors
  }
}

function clearSseSessionKeys(): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    const keysToRemove: string[] = [];
    for (let i = 0; i < window.sessionStorage.length; i += 1) {
      const k = window.sessionStorage.key(i);
      if (k && (k.startsWith(ENTRIES_STORAGE_PREFIX) || k.startsWith("rsi_sse_last_seq_"))) {
        keysToRemove.push(k);
      }
    }
    for (const k of keysToRemove) {
      window.sessionStorage.removeItem(k);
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
  const { token, isUnlocked, apiClient, requireAuth } = useAuth();
  const queryClient = useQueryClient();

  const [activeJobId, setActiveJobId] = useState<string | null>(() => readActiveJobFromSession());
  const [isDrawerOpen, setDrawerOpen] = useState<boolean>(() => Boolean(readActiveJobFromSession()));
  const [transportMode, setTransportMode] = useState<SseTransportMode>("bearer");
  const [connectionStatus, setConnectionStatus] = useState<StreamConnectionStatus>("idle");
  const [streamError, setStreamError] = useState<string | null>(null);
  const [entriesByJob, setEntriesByJob] = useState<Record<string, JobStreamEntry[]>>(() =>
    readEntriesFromSession(readActiveJobFromSession())
  );
  const [lastSeqByJob, setLastSeqByJob] = useState<Record<string, number>>(() => {
    const initialId = readActiveJobFromSession();
    return initialId ? { [initialId]: getStoredLastSeq(initialId) } : {};
  });
  const [connectGeneration, setConnectGeneration] = useState<number>(0);

  const abortRef = useRef<AbortController | null>(null);
  const activeJobIdRef = useRef<string | null>(activeJobId);
  activeJobIdRef.current = activeJobId;
  const connectionStatusRef = useRef<StreamConnectionStatus>(connectionStatus);
  connectionStatusRef.current = connectionStatus;
  const entriesByJobRef = useRef<Record<string, JobStreamEntry[]>>(entriesByJob);
  entriesByJobRef.current = entriesByJob;
  const lastSeqByJobRef = useRef<Record<string, number>>(lastSeqByJob);
  lastSeqByJobRef.current = lastSeqByJob;

  const invalidateDomainCaches = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    void queryClient.invalidateQueries({ queryKey: ["tracks"] });
    void queryClient.invalidateQueries({ queryKey: ["ledger"] });
    void queryClient.invalidateQueries({ queryKey: ["meta"] });
    void queryClient.invalidateQueries({ queryKey: ["knowledge"] });
    void queryClient.invalidateQueries({ queryKey: ["external-repos"] });
    void queryClient.invalidateQueries({ queryKey: ["system", "env"] });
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
    clearSseSessionKeys();
    setDrawerOpen(false);
    setConnectionStatus("idle");
    setStreamError(null);
    setEntriesByJob({});
    setLastSeqByJob({});
  }, []);

  // Clear local stream state and cached SSE entries when session locks
  useEffect(() => {
    if (!isUnlocked) {
      if (abortRef.current) {
        abortRef.current.abort();
        abortRef.current = null;
      }
      setActiveJobId(null);
      writeActiveJobToSession(null);
      clearSseSessionKeys();
      setDrawerOpen(false);
      setConnectionStatus("idle");
      setStreamError(null);
      setEntriesByJob({});
      setLastSeqByJob({});
    }
  }, [isUnlocked]);

  useEffect(() => {
    if (!isUnlocked || !activeJobId) {
      return;
    }

    if (abortRef.current) {
      abortRef.current.abort();
    }
    const controller = new AbortController();
    abortRef.current = controller;
    setStreamError(null);

    const currentEntries = entriesByJobRef.current[activeJobId] ?? [];
    const initialSeq =
      currentEntries.length > 0
        ? (lastSeqByJobRef.current[activeJobId] ?? getStoredLastSeq(activeJobId))
        : 0;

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
        if (entry.eventType === "progress") {
          void queryClient.invalidateQueries({ queryKey: ["jobs", "summary"] });
        }
        setEntriesByJob((prev) => {
          const existing = prev[activeJobId] ?? [];
          if (entry.seq !== null && existing.some((item) => item.seq === entry.seq)) {
            return prev;
          }
          const nextEntries = appendToRingBuffer(existing, entry, SSE_RING_BUFFER_CAP);
          return {
            ...prev,
            [activeJobId]: nextEntries,
          };
        });
      },
      onTerminal: () => {
        invalidateDomainCaches();
      },
      onError: (err) => {
        if (!controller.signal.aborted) {
          if (err instanceof RsiApiClientError && err.status === 401) {
            requireAuth(err.message);
          }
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
  }, [
    activeJobId,
    isUnlocked,
    token,
    transportMode,
    connectGeneration,
    apiClient,
    fetchImpl,
    invalidateDomainCaches,
    queryClient,
    requireAuth,
  ]);

  useEffect(() => {
    if (!activeJobId) {
      return;
    }
    const list = entriesByJob[activeJobId];
    if (list && list.length > 0) {
      writeEntriesToSession(activeJobId, list);
    }
  }, [activeJobId, entriesByJob]);

  const openJobStream = useCallback(
    (jobId: string, options?: { expandDrawer?: boolean }) => {
      const cached = readEntriesFromSession(jobId);
      const cachedList = cached[jobId];
      if (cachedList && cachedList.length > 0) {
        setEntriesByJob((prev) =>
          (prev[jobId]?.length ?? 0) > 0 ? prev : { ...prev, [jobId]: cachedList }
        );
        setLastSeqByJob((prev) => ({
          ...prev,
          [jobId]: Math.max(prev[jobId] ?? 0, getStoredLastSeq(jobId)),
        }));
      }
      const sameJob = activeJobIdRef.current === jobId;
      const status = connectionStatusRef.current;
      const skipReconnect =
        sameJob && (status === "connecting" || status === "streaming" || status === "closed");

      if (!sameJob) {
        setActiveJobId(jobId);
        writeActiveJobToSession(jobId);
      } else {
        writeActiveJobToSession(jobId);
      }
      if (options?.expandDrawer !== false) {
        setDrawerOpen(true);
      }
      if (sameJob && !skipReconnect) {
        setConnectGeneration((g) => g + 1);
      }
    },
    []
  );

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
