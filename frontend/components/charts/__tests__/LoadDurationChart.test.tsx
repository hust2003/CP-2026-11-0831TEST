import { render, screen } from "@testing-library/react";
import { LoadDurationChart } from "../LoadDurationChart";

describe("LoadDurationChart", () => {
  it("renders empty state", () => {
    render(<LoadDurationChart demand={[]} zoneIds={[]} />);
    expect(screen.getByText("无数据")).toBeInTheDocument();
  });

  it("renders typical-day chart with legacy props", () => {
    render(
      <LoadDurationChart demand={[[10, 5, 8], [4, 2, 6]]} zoneIds={["z0", "z1"]} />,
    );
    expect(screen.getByTestId("load-duration-chart")).toBeInTheDocument();
  });

  it("renders full-season chart when fullSeasonDemand provided", () => {
    render(
      <LoadDurationChart
        demand={[[1]]}
        zoneIds={["z0"]}
        fullSeasonDemand={[[9, 3, 6], [2, 1, 1]]}
      />,
    );
    expect(screen.getByTestId("load-duration-chart")).toBeInTheDocument();
  });
});
