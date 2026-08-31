export function LoadingSkeleton() {
  return (
    <div className="absolute inset-0 flex items-center justify-center bg-background/80">
      <div className="h-64 w-full max-w-2xl animate-pulse rounded-lg bg-surface-2" />
    </div>
  );
}
