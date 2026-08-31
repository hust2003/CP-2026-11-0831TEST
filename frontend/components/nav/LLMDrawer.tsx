"use client";

import { useState, useCallback } from "react";
import { LLMChat } from "@/components/llm/LLMChat";
import { useAppStore } from "@/store/useAppStore";

export function LLMDrawer() {
  const [open, setOpen] = useState(false);
  const toggle = useCallback(() => setOpen((v) => !v), []);
  const scenarioId = useAppStore((s) => s.scenarioId);

  return (
    <>
      {!open && (
        <button
          onClick={toggle}
          className="fixed bottom-6 right-6 z-50 flex h-12 w-12 items-center justify-center rounded-full bg-accent text-on-accent shadow-lg hover:bg-accent transition-colors"
          title="LLM 协驾"
        >
          <span className="text-xl">💬</span>
        </button>
      )}
      {open && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/40" onClick={toggle} />
          <div className="relative z-10 flex h-full w-full max-w-md flex-col border-l border-border bg-background shadow-2xl">
            <div className="flex items-center justify-between border-b border-border p-3">
              <span className="text-sm font-semibold text-foreground">ThermaNexus 协驾</span>
              <button onClick={toggle} className="text-muted hover:text-muted text-lg">×</button>
            </div>
            <div className="flex-1 overflow-hidden">
              <LLMChat scenarioId={scenarioId ?? "xian-001"} />
            </div>
          </div>
        </div>
      )}
    </>
  );
}
