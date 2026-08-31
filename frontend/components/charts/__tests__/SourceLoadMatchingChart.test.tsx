import { render, screen } from "@testing-library/react";
import { SourceLoadMatchingChart } from "../SourceLoadMatchingChart";
import type { MatchingReport } from "@/types/scenario";

const baseReport: MatchingReport = {
  matchingDegreePct: 88.5,
  peakValleyGapMw: 40.0,
  overSupplyMwh: 120.0,
  underSupplyMwh: 30.0,
  balancedMwh: 850.0,
  overHours: 10,
  underHours: 4,
  totalHours: 288,
  totalSupplyMwh: 970.0,
  totalDemandMwh: 880.0,
  peakGapMw: 5.0,
  sourceLoadMatrix: {
    gas_boiler: { "0.00-0.25": 200, "0.25-0.50": 150, "0.50-0.75": 100, "0.75-1.00": 50 },
    ashp: { "0.00-0.25": 50, "0.25-0.50": 100, "0.50-0.75": 150, "0.75-1.00": 200 },
  },
  quantileBins: [0.0, 0.25, 0.5, 0.75, 1.0],
  totalMwh: 970.0,
  tUpper: 24.0,
  tLower: 18.0,
};

describe("SourceLoadMatchingChart", () => {
  it("renders KPI summary with matching degree", () => {
    render(<SourceLoadMatchingChart report={baseReport} />);
    expect(screen.getByTestId("kpi-matching")).toHaveTextContent("匹配度");
    expect(screen.getByTestId("kpi-matching")).toHaveTextContent("88.5%");
    expect(screen.getByTestId("kpi-over")).toHaveTextContent("120 MWh");
    expect(screen.getByTestId("kpi-under")).toHaveTextContent("30 MWh");
  });

  it("renders source-load matrix heatmap by default", () => {
    render(<SourceLoadMatchingChart report={baseReport} />);
    expect(screen.getByTestId("matching-matrix-heatmap")).toBeInTheDocument();
    expect(screen.getByText("gas_boiler")).toBeInTheDocument();
    expect(screen.getByText("ashp")).toBeInTheDocument();
  });

  it("renders over/under supply chart", () => {
    render(<SourceLoadMatchingChart report={baseReport} />);
    expect(screen.getByTestId("over-under-supply-chart")).toBeInTheDocument();
  });

  it("renders zone demand heatmap when heatmapMode=zone", () => {
    render(
      <SourceLoadMatchingChart
        report={baseReport}
        heatmapMode="zone"
        zoneDemand={[[1, 2, 3], [4, 5, 6]]}
        zoneIds={["z0", "z1"]}
      />,
    );
    expect(screen.getByTestId("zone-demand-heatmap")).toBeInTheDocument();
    expect(screen.getByText("z0")).toBeInTheDocument();
  });

  it("renders empty state when matrix is empty", () => {
    const empty: MatchingReport = { ...baseReport, sourceLoadMatrix: {} };
    render(<SourceLoadMatchingChart report={empty} heatmapMode="source" />);
    expect(screen.getByText("无数据")).toBeInTheDocument();
  });
});
