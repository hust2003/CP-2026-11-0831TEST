import { render, screen } from "@testing-library/react";
import { HeatmapChart } from "../HeatmapChart";

describe("HeatmapChart", () => {
  it("renders empty state", () => {
    render(<HeatmapChart demand={[]} zoneIds={[]} timestepLabels={[]} />);
    expect(screen.getByText("无数据")).toBeInTheDocument();
  });

  it("renders demand heatmap with legacy props", () => {
    render(
      <HeatmapChart
        demand={[[1, 2], [3, 4]]}
        zoneIds={["z0", "z1"]}
        timestepLabels={["t0", "t1"]}
      />,
    );
    expect(screen.getByTestId("heatmap-chart")).toBeInTheDocument();
    expect(screen.getByText("z0")).toBeInTheDocument();
  });

  it("renders source-load matching matrix when provided", () => {
    render(
      <HeatmapChart
        demand={[]}
        zoneIds={[]}
        timestepLabels={[]}
        sourceLoadMatrix={{
          gas_boiler: { "0": 100, "100": 50 },
          ashp: { "0": 30, "100": 200 },
        }}
      />,
    );
    expect(screen.getByTestId("source-load-heatmap")).toBeInTheDocument();
    expect(screen.getByText("gas_boiler")).toBeInTheDocument();
    expect(screen.getByText("ashp")).toBeInTheDocument();
    // bins sorted numerically
    const labels = Array.from(screen.getAllByRole("columnheader")).map(
      (el) => el.textContent,
    );
    expect(labels).toEqual(["源", "0", "100"]);
  });
});
