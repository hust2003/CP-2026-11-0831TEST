/**
 * S11 能流图 flows 构造层测试——守恒边集 + 损失边存在 + 无孤立节点 + DAG。
 *
 * 样例与后端 analysis 测试同一手工守恒样例（C2 季节总合）：
 *   z0：源 1500+330=1830；出发 q⁺=300 + 管损 30 → 需求 1500
 *   z1：到达 300×0.95=285 + 源 65 + 储净放 50 → 需求 400
 */
import {
  buildEnergyFlowFlows,
  demandNode,
  energyFlowMetrics,
  PRIMARY_NETWORK,
  sourceNode,
  storageNode,
  zoneNode,
} from "@/lib/energy-flow";
import type { EnergyFlowSummary, SankeyFlow } from "@/types/scenario";

const EF: EnergyFlowSummary = {
  sources: {
    gas_chp: { z0: 1500, z1: 65 },
    coal_boiler: { z0: 330 },
  },
  demand: { z0: 1500, z1: 400 },
  pipes: {
    "0": { from: "z0", to: "z1", plusMwh: 300, minusMwh: 0, lossMwh: 30, pumpElecMwh: 6 },
  },
  substationLoss: { z1: 15 },
  storage: { sto0: { z1: 50 } },
  totals: {
    sourceMwh: 1895, demandMwh: 1900, pipeLossMwh: 30, substationLossMwh: 15,
    storageNetMwh: 50, storageChargeMwh: 100, storageDischargeMwh: 150,
    pumpElecMwh: 6, residualMwh: 0,
  },
  conservation: { balanced: true, residualMwh: 0 },
};

/** 节点入/出流总和（按边集统计）。 */
function inOut(flows: SankeyFlow[]): Map<string, { in: number; out: number }> {
  const m = new Map<string, { in: number; out: number }>();
  for (const f of flows) {
    const s = m.get(f.source) ?? { in: 0, out: 0 };
    s.out += f.value;
    m.set(f.source, s);
    const t = m.get(f.target) ?? { in: 0, out: 0 };
    t.in += f.value;
    m.set(f.target, t);
  }
  return m;
}

/** 节点深度（最长路径拓扑序）；返回 false = 存在环。 */
function acyclicDepths(flows: SankeyFlow[]): { depths: Map<string, number>; ok: boolean } {
  const byTarget = new Map<string, SankeyFlow[]>();
  for (const f of flows) {
    byTarget.set(f.target, [...(byTarget.get(f.target) ?? []), f]);
  }
  const depths = new Map<string, number>();
  const visiting = new Set<string>();
  const visit = (id: string): number => {
    if (depths.has(id)) return depths.get(id)!;
    if (visiting.has(id)) return -1; // cycle
    visiting.add(id);
    const preds = (byTarget.get(id) ?? []).map((f) => f.source);
    const d = preds.length === 0 ? 0 : 1 + Math.max(...preds.map(visit));
    visiting.delete(id);
    depths.set(id, d);
    return d;
  };
  for (const f of flows) {
    visit(f.source);
    visit(f.target);
  }
  return { depths, ok: ![...depths.values()].includes(-1) };
}

const EPS = 1e-6;

describe("buildEnergyFlowFlows", () => {
  it("边集精确匹配（源→zone / zone↔一级网 / zone→需求 / 损失边 / 储边）", () => {
    const flows = buildEnergyFlowFlows(EF);
    expect(flows).toEqual([
      { source: "源:gas_chp", target: "zone:z0", value: 1500 },
      { source: "源:gas_chp", target: "zone:z1", value: 65 },
      { source: "源:coal_boiler", target: "zone:z0", value: 330 },
      // z0 净出口 300 → zone → 一级网；管损扣在 src 端 zone
      { source: "zone:z0", target: PRIMARY_NETWORK, value: 300 },
      { source: "zone:z0", target: "管损", value: 30 },
      { source: "zone:z0", target: "需求:z0", value: 1500 },
      // z1 净进口 285（毛到达 300 − 换热站损 15）
      { source: PRIMARY_NETWORK, target: "zone:z1", value: 285 },
      { source: "zone:z1", target: "需求:z1", value: 400 },
      // 换热站损从一级网侧
      { source: PRIMARY_NETWORK, target: "换热站损", value: 15 },
      // 储净放 → zone
      { source: "储:sto0", target: "zone:z1", value: 50 },
      { source: "电网泵电", target: "泵耗", value: 6 },
    ]);
  });

  it("守恒边集：中间节点出入平衡 + 全局守恒（Σ源 + Σ储放 = Σ需求 + Σ损）", () => {
    const flows = buildEnergyFlowFlows(EF);
    const io = inOut(flows);
    // 中间节点（zone/一级网）严格出入平衡；源/储为源点，需求/损为汇点
    const balancedNodes = ["zone:z0", "zone:z1", PRIMARY_NETWORK];
    for (const id of balancedNodes) {
      const { in: i, out } = io.get(id) ?? { in: 0, out: 0 };
      expect(Math.abs(i - out)).toBeLessThan(EPS);
    }
    // 全局守恒（含泵电）：Σ源 + Σ储放 + Σ泵电 = Σ需求 + Σ损
    const sourceOut = ["源:gas_chp", "源:coal_boiler", "储:sto0", "电网泵电"]
      .reduce((s, id) => s + (io.get(id)?.out ?? 0), 0);
    const sinkIn = ["需求:z0", "需求:z1", "管损", "换热站损", "泵耗"]
      .reduce((s, id) => s + (io.get(id)?.in ?? 0), 0);
    expect(sourceOut).toBeCloseTo(sinkIn);
    expect(sourceOut).toBeCloseTo(1895 + 50 + 6);
    // 热侧守恒（不含泵电——电侧不参与热平衡）：Σ源 + Σ储放 = Σ需求 + Σ管损 + Σ换热站损
    const heatSource = ["源:gas_chp", "源:coal_boiler", "储:sto0"]
      .reduce((s, id) => s + (io.get(id)?.out ?? 0), 0);
    const heatSink = ["需求:z0", "需求:z1", "管损", "换热站损"]
      .reduce((s, id) => s + (io.get(id)?.in ?? 0), 0);
    expect(heatSource).toBeCloseTo(heatSink);
    expect(heatSource).toBeCloseTo(1895 + 50);
  });

  it("损失边存在：管损 / 换热站损 / 泵耗", () => {
    const flows = buildEnergyFlowFlows(EF);
    const targets = new Set(flows.map((f) => f.target));
    expect(targets.has("管损")).toBe(true);
    expect(targets.has("换热站损")).toBe(true);
    expect(targets.has("泵耗")).toBe(true);
    const pump = flows.find((f) => f.target === "泵耗");
    expect(pump?.value).toBeCloseTo(6);
    const sub = flows.find((f) => f.target === "换热站损");
    expect(sub?.value).toBeCloseTo(15);
  });

  it("无孤立节点：summary 中每个源/zone/储都出现在边集中", () => {
    const flows = buildEnergyFlowFlows(EF);
    const ids = new Set(flows.flatMap((f) => [f.source, f.target]));
    expect(ids.has(sourceNode("gas_chp"))).toBe(true);
    expect(ids.has(sourceNode("coal_boiler"))).toBe(true);
    expect(ids.has(zoneNode("z0"))).toBe(true);
    expect(ids.has(zoneNode("z1"))).toBe(true);
    expect(ids.has(storageNode("sto0"))).toBe(true);
    expect(ids.has(demandNode("z0"))).toBe(true);
    expect(ids.has(demandNode("z1"))).toBe(true);
    expect(ids.has(PRIMARY_NETWORK)).toBe(true);
  });

  it("边集为 DAG（拓扑深度全部有限）", () => {
    const flows = buildEnergyFlowFlows(EF);
    const { depths, ok } = acyclicDepths(flows);
    expect(ok).toBe(true);
    expect(depths.get("源:gas_chp")).toBe(0);
    expect(depths.get("zone:z0")).toBe(1);
    expect(depths.get(PRIMARY_NETWORK)).toBe(2);
    expect(depths.get("zone:z1")).toBe(3);
    expect(depths.get("需求:z1")).toBe(4);
  });

  it("储净充：zone → 储 边（反向）", () => {
    const ef: EnergyFlowSummary = {
      ...EF,
      sources: { gas_chp: { z0: 2050 } },
      demand: { z0: 1900 },
      pipes: {},
      substationLoss: {},
      storage: { sto0: { z0: -50 } }, // 净充 50
      totals: {
        sourceMwh: 2050, demandMwh: 1900, pipeLossMwh: 0, substationLossMwh: 0,
        storageNetMwh: -50, storageChargeMwh: 150, storageDischargeMwh: 100,
        pumpElecMwh: 0, residualMwh: 0,
      },
    };
    const flows = buildEnergyFlowFlows(ef);
    expect(flows).toContainEqual({ source: "zone:z0", target: "储:sto0", value: 50 });
    // 无管网 → 无一级网/损失边（泵耗 0 不产生节点）
    const ids = new Set(flows.flatMap((f) => [f.source, f.target]));
    expect(ids.has(PRIMARY_NETWORK)).toBe(false);
    expect(ids.has("泵耗")).toBe(false);
  });

  it("零能耗边被过滤（value ≤ 0 不入边集）", () => {
    const ef: EnergyFlowSummary = {
      sources: { gas_chp: { z0: 100 } },
      demand: { z0: 100 },
      pipes: {
        "0": { from: "z0", to: "z1", plusMwh: 0, minusMwh: 0, lossMwh: 0, pumpElecMwh: 0 },
      },
      substationLoss: {},
      storage: {},
      totals: {
        sourceMwh: 100, demandMwh: 100, pipeLossMwh: 0, substationLossMwh: 0,
        storageNetMwh: 0, storageChargeMwh: 0, storageDischargeMwh: 0,
        pumpElecMwh: 0, residualMwh: 0,
      },
      conservation: { balanced: true, residualMwh: 0 },
    };
    const flows = buildEnergyFlowFlows(ef);
    expect(flows).toEqual([
      { source: "源:gas_chp", target: "zone:z0", value: 100 },
      { source: "zone:z0", target: "需求:z0", value: 100 },
    ]);
  });
});

describe("energyFlowMetrics", () => {
  it("效率指标与后端 analysis 同口径（源 1895 / 损 30+15 / 泵 6 / 储放 150）", () => {
    const m = energyFlowMetrics(EF);
    expect(m.deliveryEfficiency).toBeCloseTo(1 - 45 / 1895);
    expect(m.systemEfficiency).toBeCloseTo(1900 / 1895);
    expect(m.networkLossRate).toBeCloseTo(30 / 1895);
    expect(m.substationLossRate).toBeCloseTo(15 / 1895);
    expect(m.pumpEnergyRate).toBeCloseTo(6 / 1895);
    expect(m.storageCycleMwh).toBeCloseTo(150);
  });
});
