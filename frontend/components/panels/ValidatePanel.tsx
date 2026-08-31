"use client";

import { useEffect, useState } from "react";
import type { OversupplyCheck } from "@/types/scenario";
import { useAppStore } from "@/store/useAppStore";
import { runDiagnosticsFlow, runValidationFlow } from "@/store/asyncActions";
import { anomalyLabel } from "@/lib/anomaly-transform";
import { ComparisonChart } from "@/components/charts/ComparisonChart";

/**
 * 过供热/欠供热校验段（S5）——后验校验带 [18, 24]°C 目标区间命中率、
 * 超限时长、最大偏差、per-zone 定位（哪 zone 何时段）。与舒适度统计
 * （C7 [18, 22]°C）是两套语义：校验带是仿真后的验收区间。
 */
function OversupplySection({ check }: { check: OversupplyCheck }) {
  const ratioPct = (check.inBandRatio * 100).toFixed(1);
  const zoneEntries = Object.entries(check.zones);
  return (
    <div
      className={`mt-2 rounded border p-2 text-xs ${
        check.exceedsThreshold
          ? "border-amber-500/40 bg-amber-500/10"
          : "border-border bg-surface-2/40"
      }`}
    >
      <div className="mb-1 flex items-center justify-between">
        <span className="text-[10px] text-muted">
          过供热/欠供热校验带 [{check.tLower}°C, {check.tUpper}°C]
        </span>
        <span
          className={`tabular-nums ${
            check.exceedsThreshold ? "text-accent" : "text-accent-2"
          }`}
        >
          {check.exceedsThreshold
            ? "超限 > 10%（仅报告，不改调度）"
            : "校验通过"}
        </span>
      </div>
      <div className="grid grid-cols-4 gap-2">
        <div className="rounded bg-surface-2/60 p-1.5">
          <div className="text-[10px] text-muted">目标区间命中率</div>
          <div className="tabular-nums">{ratioPct}%</div>
        </div>
        <div className="rounded bg-surface-2/60 p-1.5">
          <div className="text-[10px] text-muted">过供热</div>
          <div className="tabular-nums text-accent">
            {check.oversupplyHours}h
          </div>
        </div>
        <div className="rounded bg-surface-2/60 p-1.5">
          <div className="text-[10px] text-muted">欠供热</div>
          <div className="tabular-nums text-sky-400">
            {check.undersupplyHours}h
          </div>
        </div>
        <div className="rounded bg-surface-2/60 p-1.5">
          <div className="text-[10px] text-muted">最大偏差</div>
          <div className="tabular-nums">
            {Math.max(check.maxOvershootC, check.maxUndershootC).toFixed(1)}°C
          </div>
        </div>
      </div>
      {check.exceedsThreshold && zoneEntries.length > 0 && (
        <div className="mt-1.5 max-h-20 space-y-0.5 overflow-y-auto">
          {zoneEntries.map(([z, zc]) => {
            const viol =
              zc.firstViolationH == null
                ? null
                : `t${zc.firstViolationH}–t${zc.lastViolationH ?? zc.firstViolationH}`;
            return (
              <p key={z} className="font-mono text-[10px] text-muted">
                zone {z} · 过 {zc.oversupplyHours}h / 欠 {zc.undersupplyHours}h
                {viol != null && ` · ${viol}`}
              </p>
            );
          })}
        </div>
      )}
    </div>
  );
}

const STRESS_TESTS = [
  { id: "extreme_cold", label: "极寒" },
  { id: "waste_heat_failure", label: "余热中断" },
  { id: "pipe_break", label: "爆管" },
];

/**
 * Validate tab — hourly LP-vs-sim comparison + comfort summary from
 * /validate, diagnostics (violations / utilization / anomalies) from
 * /diagnostics.  Stress tests stay disabled (no backend service yet).
 */
export function ValidatePanel() {
  const scenarioId = useAppStore((s) => s.scenarioId);
  const validationResult = useAppStore((s) => s.validationResult);
  const diagnosticsResult = useAppStore((s) => s.diagnosticsResult);
  const anomalies = useAppStore((s) => s.anomalies);

  const [busy, setBusy] = useState<"idle" | "validate" | "diagnostics">("idle");
  const [sourceId, setSourceId] = useState<string>("");

  useEffect(() => {
    if (!sourceId && validationResult && validationResult.hourly[0]) {
      const keys = Object.keys(validationResult.hourly[0].lpDispatch);
      if (keys[0]) setSourceId(keys[0]);
    }
  }, [validationResult, sourceId]);

  const hourlyChartData = validationResult?.hourly.map((h) => ({
    time: h.time,
    lpDispatch: h.lpDispatch[sourceId] ?? 0,
    simDispatch: h.simDispatch[sourceId] ?? 0,
  }));

  const handleValidate = () => {
    if (!scenarioId || busy !== "idle") return;
    setBusy("validate");
    void runValidationFlow(scenarioId).finally(() => setBusy("idle"));
  };

  const handleDiagnostics = () => {
    if (!scenarioId || busy !== "idle") return;
    setBusy("diagnostics");
    void runDiagnosticsFlow(scenarioId).finally(() => setBusy("idle"));
  };

  const comfort = validationResult?.comfort;

  return (
    <div className="space-y-3">
      {/* ── Validation ── */}
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-medium">极寒季验证（LP vs 仿真）</h3>
          <button
            onClick={handleValidate}
            disabled={busy !== "idle" || !scenarioId}
            className="rounded bg-accent-2/20 px-3 py-1 text-xs text-accent-2 disabled:opacity-40"
          >
            {busy === "validate" ? "验证中（约 40s）…" : "运行验证"}
          </button>
        </div>

        {validationResult ? (
          <>
            <div className="mb-1 flex items-center gap-2">
              <span className="text-[10px] text-muted">热源对比:</span>
              <select
                value={sourceId}
                onChange={(e) => setSourceId(e.target.value)}
                className="rounded border border-border bg-surface-2 px-1.5 py-0.5 text-[10px]"
              >
                {Object.keys(validationResult.hourly[0]?.lpDispatch ?? {}).map(
                  (k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ),
                )}
              </select>
            </div>
            {hourlyChartData && <ComparisonChart hourly={hourlyChartData} sourceId={sourceId} />}
            {comfort && (
              <div className="mt-2 grid grid-cols-3 gap-2 text-xs">
                <div className="rounded bg-surface-2/60 p-2">
                  <div className="text-[10px] text-muted">总时长</div>
                  <div className="tabular-nums">{comfort.totalHours}h</div>
                </div>
                <div className="rounded bg-surface-2/60 p-2">
                  <div className="text-[10px] text-muted">舒适越限</div>
                  <div className={`tabular-nums ${comfort.violationHours > 0 ? "text-accent" : "text-accent-2"}`}>
                    {comfort.violationHours}h
                  </div>
                </div>
                <div className="rounded bg-surface-2/60 p-2">
                  <div className="text-[10px] text-muted">最大超调</div>
                  <div className="tabular-nums">{comfort.maxOvershootC.toFixed(1)}°C</div>
                </div>
              </div>
            )}
            {validationResult?.oversupplyCheck && (
              <OversupplySection check={validationResult.oversupplyCheck} />
            )}
          </>
        ) : (
          <p className="py-4 text-center text-xs text-muted">
            {busy === "validate"
              ? "投资 LP → 全季运行 LP → 对比中…"
              : "尚未运行 — 验证 LP 最优调度与仿真的一致性"}
          </p>
        )}
      </div>

      {/* ── Diagnostics ── */}
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-medium">运行诊断</h3>
          <button
            onClick={handleDiagnostics}
            disabled={busy !== "idle" || !scenarioId}
            className="rounded bg-surface-2 px-3 py-1 text-xs text-muted disabled:opacity-40"
          >
            {busy === "diagnostics" ? "诊断中（约 20s）…" : "运行诊断"}
          </button>
        </div>

        {diagnosticsResult ? (
          <div className="space-y-2 text-xs">
            <div className="flex justify-between text-[10px] text-muted">
              <span>管网效率 {((diagnosticsResult.networkEfficiency ?? 0) * 100).toFixed(1)}%</span>
              <span>{diagnosticsResult.constraintViolations.length} 项约束违规</span>
            </div>
            <div className="max-h-24 space-y-0.5 overflow-y-auto">
              {diagnosticsResult.constraintViolations.map((v, i) => (
                <p key={i} className="font-mono text-[10px] text-muted">
                  {v.constraintName}
                  {v.zone != null && ` · zone ${v.zone}`}
                  {v.timestep != null && ` @t${v.timestep}`} · severity {v.severity.toFixed(1)}
                </p>
              ))}
            </div>
            <div>
              <p className="mb-1 text-[10px] text-muted">源利用率</p>
              <div className="space-y-1">
                {Object.entries(diagnosticsResult.sourceUtilization).map(([src, u]) => (
                  <div key={src} className="flex items-center gap-2">
                    <span className="w-24 truncate font-mono text-[10px]">{src}</span>
                    <div className="h-1.5 flex-1 overflow-hidden rounded bg-surface-2">
                      <div
                        className={`h-full ${u > 0.9 ? "bg-accent" : "bg-accent-2"}`}
                        style={{ width: `${Math.min(u * 100, 100)}%` }}
                      />
                    </div>
                    <span className="w-8 text-right font-mono text-[10px]">
                      {(u * 100).toFixed(0)}%
                    </span>
                  </div>
                ))}
              </div>
            </div>
            <div>
              <p className="mb-1 text-[10px] text-muted">异常（{diagnosticsResult.anomalies.length}）</p>
              <div className="max-h-24 space-y-0.5 overflow-y-auto">
                {diagnosticsResult.anomalies.map((a) => (
                  <p key={a.deviceId} className="text-[10px]">
                    {anomalyLabel(a)}
                  </p>
                ))}
              </div>
            </div>
            {anomalies.length > 0 && (
              <p className="text-[10px] text-muted">
                {anomalies.length} 项已标注到地图
              </p>
            )}
          </div>
        ) : (
          <p className="py-3 text-center text-xs text-muted">
            尚未运行 — 检查约束违规、源利用率与效率异常
          </p>
        )}
      </div>

      {/* ── Stress tests (disabled: no backend service) ── */}
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">压力测试</h3>
        <div className="space-y-1">
          {STRESS_TESTS.map((t) => (
            <button
              key={t.id}
              disabled
              title="需要 ThermaSim 压力测试服务（未接入）"
              className="w-full cursor-not-allowed rounded bg-surface-2 px-3 py-2 text-left text-xs opacity-50"
            >
              {t.label} <span className="ml-1 text-[10px]">🔒 未接入</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
