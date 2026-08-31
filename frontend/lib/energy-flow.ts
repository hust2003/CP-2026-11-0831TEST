/**
 * S11 系统能流图 flows 构造层——EnergyFlowSummary → 分层 Sankey 边集。
 *
 * 纯函数：summary 进 → SankeyFlow[] 出（渲染器无关，SankeyChart 复用）。
 *
 * 图结构（每节点精确守恒——C2 节点流平衡季节总合）：
 *
 *   源:{i} ──Σ x_out──▶ zone:{z} ──净出口──▶ 一级网 ──净进口──▶ zone:{z} ──▶ 需求:{z}
 *   储:{s} ──净放─────▶ zone:{z} ◀──净充──── 储:{s}
 *   zone:{z} ──▶ 管损（src 端单扣）      一级网 ──▶ 换热站损（到达端折减）
 *   电网泵电 ──▶ 泵耗（电侧，不参与热守恒）
 *
 * 守恒约定（与 thermanexus/analysis/energy_flow.py 同一契约）：
 *   - import[z] = 毛到达 − 换热站损[z]（净到达；换热站损从一级网侧出边，
 *     一级网出入平衡 = Σ净进口 + Σ换热站损 = Σ净出口）。
 *   - 源/zone/一级网/需求节点出入平衡；储为缓冲节点（净放/净充单边）；
 *     管损/换热站损/泵耗为汇点，电网泵电为源点。
 *   - 边值 ≤ 1e-6 过滤（零能耗不产生边 → 无孤立节点）。
 */

import type { EnergyFlowSummary, SankeyFlow } from "@/types/scenario";

export const PRIMARY_NETWORK = "一级网";
export const PIPE_LOSS_NODE = "管损";
export const SUBSTATION_LOSS_NODE = "换热站损";
export const PUMP_LOSS_NODE = "泵耗";
export const PUMP_GRID_NODE = "电网泵电";

const EPS = 1e-6;

/** 源节点 id（答辩/页面展示用）。 */
export function sourceNode(id: string): string {
  return `源:${id}`;
}

/** zone 节点 id。 */
export function zoneNode(id: string): string {
  return `zone:${id}`;
}

/** 储节点 id。 */
export function storageNode(id: string): string {
  return `储:${id}`;
}

/** 需求节点 id。 */
export function demandNode(id: string): string {
  return `需求:${id}`;
}

/**
 * EnergyFlowSummary → 分层 Sankey 边集（源→一级网→zone→需求/储 + 损失边）。
 *
 * 边集为 DAG（源/储 → zone → 一级网 → zone → 需求/损失；储充反向走
 * zone → 储），且每个源/zone/一级网/需求节点严格出入平衡（容差 1e-6）。
 *
 * @param ef 供热季系统能流汇总（/operation 端点 energyFlow 字段）
 * @returns Sankey 边集（value > 1e-6 才入边）
 */
export function buildEnergyFlowFlows(ef: EnergyFlowSummary): SankeyFlow[] {
  const flows: SankeyFlow[] = [];
  const push = (source: string, target: string, value: number) => {
    if (value > EPS) {
      flows.push({ source, target, value });
    }
  };

  // 1. 源 → zone（逐源逐区出力）
  for (const [srcId, zones] of Object.entries(ef.sources)) {
    for (const [zId, mwh] of Object.entries(zones)) {
      push(sourceNode(srcId), zoneNode(zId), mwh);
    }
  }

  // 2. 管段 → 逐 zone 毛到达 / 毛出发 / 管损（src 端单扣）
  const grossArrival: Record<string, number> = {};
  const grossDeparture: Record<string, number> = {};
  const pipeLossByZone: Record<string, number> = {};
  for (const pipe of Object.values(ef.pipes)) {
    // q⁺: from → to；q⁻: to → from（到达端折换热站损）
    grossArrival[pipe.to] = (grossArrival[pipe.to] ?? 0) + pipe.plusMwh;
    grossDeparture[pipe.from] = (grossDeparture[pipe.from] ?? 0) + pipe.plusMwh;
    grossArrival[pipe.from] = (grossArrival[pipe.from] ?? 0) + pipe.minusMwh;
    grossDeparture[pipe.to] = (grossDeparture[pipe.to] ?? 0) + pipe.minusMwh;
    pipeLossByZone[pipe.from] = (pipeLossByZone[pipe.from] ?? 0) + pipe.lossMwh;
  }

  // 3. zone 节点边（净进口/净出口约定——保 DAG）
  let substationLossTotal = 0;
  for (const [zId, mwh] of Object.entries(ef.substationLoss)) {
    substationLossTotal += mwh;
  }
  const zoneIds = new Set([
    ...Object.keys(ef.demand),
    ...Object.keys(ef.substationLoss),
    ...Object.keys(grossArrival),
    ...Object.keys(grossDeparture),
    ...Object.keys(pipeLossByZone),
  ]);
  for (const zId of zoneIds) {
    const arrival = grossArrival[zId] ?? 0;
    const substLoss = ef.substationLoss[zId] ?? 0;
    const importMwh = arrival - substLoss; // 净到达（换热站损已在到达端折减）
    const exportMwh = grossDeparture[zId] ?? 0;
    const netExport = exportMwh - importMwh;
    if (netExport > EPS) {
      push(zoneNode(zId), PRIMARY_NETWORK, netExport);
    } else if (netExport < -EPS) {
      push(PRIMARY_NETWORK, zoneNode(zId), -netExport);
    }
    push(zoneNode(zId), PIPE_LOSS_NODE, pipeLossByZone[zId] ?? 0);
    push(zoneNode(zId), demandNode(zId), ef.demand[zId] ?? 0);
  }

  // 4. 换热站损（一级网侧出边——一级网出入平衡 = 0）
  push(PRIMARY_NETWORK, SUBSTATION_LOSS_NODE, substationLossTotal);

  // 5. 储（充放净）：净放 储→zone；净充 zone→储
  for (const [stoId, zones] of Object.entries(ef.storage)) {
    for (const [zId, netMwh] of Object.entries(zones)) {
      if (netMwh > EPS) {
        push(storageNode(stoId), zoneNode(zId), netMwh);
      } else if (netMwh < -EPS) {
        push(zoneNode(zId), storageNode(stoId), -netMwh);
      }
    }
  }

  // 6. 泵耗（电侧，不参与热守恒）
  let pumpTotal = 0;
  for (const pipe of Object.values(ef.pipes)) {
    pumpTotal += pipe.pumpElecMwh;
  }
  push(PUMP_GRID_NODE, PUMP_LOSS_NODE, pumpTotal);

  return flows;
}

export interface EnergyFlowMetrics {
  /** 1 − (管损+换热站损)/源出力——源热到达 zone 节点比例 */
  deliveryEfficiency: number;
  /** 需求送达/源出力（储净放可使 >1） */
  systemEfficiency: number;
  /** 管损/源出力 */
  networkLossRate: number;
  /** 换热站损/源出力 */
  substationLossRate: number;
  /** 泵耗电/源出力（电热比） */
  pumpEnergyRate: number;
  /** 储放总量 [MWh]（储循环能量） */
  storageCycleMwh: number;
}

/**
 * 能流效率指标——与 thermanexus/analysis/energy_flow.energy_flow_metrics
 * 同口径（答辩/统计面板）。源出力 ≤ 0 时全部返回 0。
 *
 * @param ef 供热季系统能流汇总
 * @returns 效率指标
 */
export function energyFlowMetrics(ef: EnergyFlowSummary): EnergyFlowMetrics {
  const source = ef.totals.sourceMwh;
  if (source <= 0) {
    return {
      deliveryEfficiency: 0,
      systemEfficiency: 0,
      networkLossRate: 0,
      substationLossRate: 0,
      pumpEnergyRate: 0,
      storageCycleMwh: ef.totals.storageDischargeMwh,
    };
  }
  const losses = ef.totals.pipeLossMwh + ef.totals.substationLossMwh;
  return {
    deliveryEfficiency: Math.max(0, (source - losses) / source),
    systemEfficiency: ef.totals.demandMwh / source,
    networkLossRate: ef.totals.pipeLossMwh / source,
    substationLossRate: ef.totals.substationLossMwh / source,
    pumpEnergyRate: ef.totals.pumpElecMwh / source,
    storageCycleMwh: ef.totals.storageDischargeMwh,
  };
}
