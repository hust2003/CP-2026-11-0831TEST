"use client";

import { useEffect } from "react";
import { useAppStore, type Tab } from "@/store/useAppStore";
import { PreparePanel } from "@/components/panels/PreparePanel";
import { PageContent } from "@/components/PageContent";

export default function PreparePage() {
  const setTab = useAppStore((s) => s.setTab);
  useEffect(() => {
    setTab("prepare" as Tab);
  }, [setTab]);
  return (
    <div className="flex flex-1 flex-col">
      <PageContent title="数据准备">
        <PreparePanel />
      </PageContent>
    </div>
  );
}
