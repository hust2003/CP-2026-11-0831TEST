"use client";

import { useEffect } from "react";
import { useAppStore } from "@/store/useAppStore";
import { DEMO_RESULT } from "@/lib/demo-data";

/**
 * Backend health probe + offline fallback seam.
 *
 * On mount, probes the thermanexus backend (`/api/health`, 1.5s timeout):
 * - reachable → set the demo default scenario id only; the panels fetch
 *   real data on their own triggers (real-API-first policy)
 * - unreachable → seed the synthetic demo data + banner "演示数据模式",
 *   so the platform still demos with the backend down
 */
export function DemoDataLoader() {
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 1500);

    fetch("/api/health", { signal: controller.signal })
      .then((res) => {
        if (!res.ok) throw new Error(`health ${res.status}`);
        // Backend up — panels drive real API calls themselves.
        useAppStore.setState({
          scenarioId: "xian-001",
          error: null,
        });
      })
      .catch(() => {
        // Backend down — synthetic demo mode.
        useAppStore.setState({
          scenarioId: DEMO_RESULT.scenarioId,
          paretoPoints: DEMO_RESULT.paretoPoints,
          anomalies: DEMO_RESULT.anomalies,
          error: "后端未连接 — 演示数据模式",
        });
      })
      .finally(() => clearTimeout(timer));

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, []);

  return null;
}
