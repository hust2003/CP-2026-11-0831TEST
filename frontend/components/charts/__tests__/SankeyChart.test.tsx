import { render, screen } from "@testing-library/react";
import { SankeyChart } from "../SankeyChart";
import type { SankeyFlow } from "@/types/scenario";

/** S11 系统能流边集（lib/energy-flow.ts 构造层输出形状）——分层 DAG。 */
const ENERGY_FLOW_FLOWS: SankeyFlow[] = [
  { source: "源:gas_chp", target: "zone:z0", value: 1500 },
  { source: "源:coal_boiler", target: "zone:z0", value: 330 },
  { source: "zone:z0", target: "一级网", value: 300 },
  { source: "zone:z0", target: "管损", value: 30 },
  { source: "zone:z0", target: "需求:z0", value: 1500 },
  { source: "一级网", target: "zone:z1", value: 285 },
  { source: "一级网", target: "换热站损", value: 15 },
  { source: "zone:z1", target: "需求:z1", value: 400 },
  { source: "储:sto0", target: "zone:z1", value: 50 },
  { source: "电网泵电", target: "泵耗", value: 6 },
];

describe("SankeyChart", () => {
  it("renders empty state when no flows", () => {
    render(<SankeyChart flows={[]} />);
    expect(screen.getByText("无数据")).toBeInTheDocument();
  });

  it("renders all node labels (sources + intermediate + sinks)", () => {
    render(<SankeyChart flows={ENERGY_FLOW_FLOWS} />);
    for (const id of [
      "源:gas_chp",
      "源:coal_boiler",
      "zone:z0",
      "一级网",
      "zone:z1",
      "需求:z0",
      "需求:z1",
      "储:sto0",
      "管损",
      "换热站损",
      "电网泵电",
      "泵耗",
    ]) {
      expect(screen.getByText(id)).toBeInTheDocument();
    }
  });

  it("renders multi-layer columns (energy flow spans 5 layers)", () => {
    render(<SankeyChart flows={ENERGY_FLOW_FLOWS} />);
    // 源(0) → zone(1) → 一级网(2) → zone(3) → 需求/损失(4)
    for (const d of [0, 1, 2, 3, 4]) {
      expect(screen.getByTestId(`sankey-layer-${d}`)).toBeInTheDocument();
    }
  });

  it("renders an edge path per flow", () => {
    render(<SankeyChart flows={ENERGY_FLOW_FLOWS} />);
    expect(screen.getAllByTestId("sankey-edge")).toHaveLength(
      ENERGY_FLOW_FLOWS.length,
    );
  });
});
