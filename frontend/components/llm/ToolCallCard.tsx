"use client";

interface Props {
  toolName: string;
  args: Record<string, unknown>;
  result?: { success: boolean; message: string };
  isExecuting?: boolean;
}

export function ToolCallCard({ toolName, args, result, isExecuting }: Props) {
  return (
    <div className="my-2 rounded-lg border border-border-strong bg-surface/80 p-3 text-xs">
      <div className="flex items-center gap-2 mb-1">
        <span className="rounded bg-accent/15 px-1.5 py-0.5 font-mono text-accent">{toolName}</span>
        {isExecuting && <span className="text-muted animate-pulse">执行中...</span>}
        {result && (
          <span className={result.success ? "text-accent-2" : "text-accent"}>
            {result.success ? "✓ 已完成" : "✗ 失败"}
          </span>
        )}
      </div>
      <div className="text-muted font-mono">
        {JSON.stringify(args, null, 2)}
      </div>
      {result && (
        <div className={`mt-1 ${result.success ? "text-muted" : "text-accent"}`}>{result.message}</div>
      )}
    </div>
  );
}
