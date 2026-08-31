"use client";

import { useEffect } from "react";
import { useAppStore, type Tab } from "@/store/useAppStore";
import { TopologyPanel } from "@/components/panels/TopologyPanel";

export default function TopologyPage() {
  const setTab = useAppStore((s) => s.setTab);
  useEffect(() => {
    setTab("topology" as Tab);
  }, [setTab]);
  return <TopologyPanel />;
}
