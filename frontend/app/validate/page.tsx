"use client";

import { useEffect } from "react";
import { useAppStore, type Tab } from "@/store/useAppStore";
import { ValidatePanel } from "@/components/panels/ValidatePanel";

export default function ValidatePage() {
  const setTab = useAppStore((s) => s.setTab);
  useEffect(() => {
    setTab("validate" as Tab);
  }, [setTab]);
  return <ValidatePanel />;
}
