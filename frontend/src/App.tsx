import React, { useCallback, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { isNonRetryableApiError, type RsiApiClient } from "./api/client";
import { AppShell, type AppRoute } from "./components/AppShell";
import { AuthModal } from "./components/AuthModal";
import { JobsStreamPage } from "./pages/JobsStreamPage";
import { KnowledgePage } from "./pages/KnowledgePage";
import { MetaHarnessPage } from "./pages/MetaHarnessPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ParetoLedgerPage } from "./pages/ParetoLedgerPage";
import { TracksStudioPage } from "./pages/TracksStudioPage";
import { AuthProvider, useAuth } from "./state/auth";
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

function ConsoleWorkspace(): React.JSX.Element {
  const { isUnlocked } = useAuth();
  const [route, setRoute] = useState<AppRoute>("overview");
  const [focusedJobId, setFocusedJobId] = useState<string | null>(null);

  const handleNavigate = useCallback(
    (nextRoute: AppRoute, options?: { jobId?: string }) => {
      setRoute(nextRoute);
      if (options?.jobId) {
        setFocusedJobId(options.jobId);
      }
    },
    []
  );

  return (
    <>
      {!isUnlocked ? <AuthModal /> : null}
      <AppShell activeRoute={route} onNavigate={handleNavigate}>
        {route === "overview" ? <OverviewPage onNavigate={handleNavigate} /> : null}
        {route === "tracks" ? <TracksStudioPage onNavigate={handleNavigate} /> : null}
        {route === "pareto" ? <ParetoLedgerPage /> : null}
        {route === "meta" ? <MetaHarnessPage /> : null}
        {route === "knowledge" ? <KnowledgePage /> : null}
        {route === "jobs" ? <JobsStreamPage initialSelectedJobId={focusedJobId} /> : null}
      </AppShell>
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
    <QueryClientProvider client={client}>
      <AuthProvider initialClientFactory={initialClientFactory}>
        <SseProvider fetchImpl={sseFetchImpl}>
          <ConsoleWorkspace />
        </SseProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}

export default App;
