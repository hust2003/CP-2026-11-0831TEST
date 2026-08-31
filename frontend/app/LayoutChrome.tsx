"use client";

import { useAppStore } from "@/store/useAppStore";
import { retryLastFailed } from "@/store/asyncActions";
import { ErrorBanner } from "@/components/nav/ErrorBanner";
import { LoadingSkeleton } from "@/components/canvas/LoadingSkeleton";

export function LayoutChrome({ children }: { children: React.ReactNode }) {
  const isLoading = useAppStore((s) => s.isLoading);
  const error = useAppStore((s) => s.error);

  return (
    <>
      {error && (
        <ErrorBanner
          message={error}
          onRetry={() => {
            useAppStore.setState({ error: null });
            retryLastFailed();
          }}
        />
      )}
      {isLoading && <LoadingSkeleton />}
      {children}
    </>
  );
}
