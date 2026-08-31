"use client";

import { useEffect } from "react";
import { useAppStore, type Tab } from "@/store/useAppStore";
import { PlanPanel } from "@/components/panels/PlanPanel";
import { PageContent } from "@/components/PageContent";

export default function PlanPage() {
  const setTab = useAppStore((s) => s.setTab);
  useEffect(() => {
    setTab("plan" as Tab);
  }, [setTab]);
  return (
    <div className="flex flex-1 flex-col">
      <PageContent title="方案规划">
        <PlanPanel />
      </PageContent>
    </div>
  );
}
