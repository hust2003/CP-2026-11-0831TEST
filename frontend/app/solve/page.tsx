"use client";

import { useEffect } from "react";
import { useAppStore, type Tab } from "@/store/useAppStore";
import { SolvePanel } from "@/components/panels/SolvePanel";
import { PageContent } from "@/components/PageContent";

export default function SolvePage() {
  const setTab = useAppStore((s) => s.setTab);
  useEffect(() => {
    setTab("solve" as Tab);
  }, [setTab]);
  return (
    <div className="flex flex-1 flex-col">
      <PageContent title="求解管线">
        <SolvePanel />
      </PageContent>
    </div>
  );
}
