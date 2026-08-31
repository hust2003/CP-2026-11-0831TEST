'use client';
export function ErrorBanner({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="absolute left-0 right-0 top-10 z-50 flex items-center justify-between bg-accent-soft/80 px-4 py-2 text-sm text-accent">
      <span>⚠ {message}</span>
      <button onClick={onRetry} className="text-xs underline">重试</button>
    </div>
  );
}
