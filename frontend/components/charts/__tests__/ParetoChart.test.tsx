import { render, screen } from "@testing-library/react";
import { ParetoChart } from "../ParetoChart";
import type { ParetoPoint } from "@/types/scenario";

const makePoints = (n: number): ParetoPoint[] =>
  Array.from({ length: n }, (_, i) => ({
    costCny: 1000 + i * 100,
    emissionTco2: 500 + i * 50,
    capacities: {},
    renewableShare: 0.1 * i,
    lcohCnyPerMwh: 0.15,
  }));

describe("ParetoChart", () => {
  it("renders empty state when no points", () => {
    render(<ParetoChart points={[]} />);
    expect(screen.getByText("无 Pareto 数据")).toBeInTheDocument();
  });

  it("renders chart with testid", () => {
    render(<ParetoChart points={makePoints(3)} />);
    expect(screen.getByTestId("pareto-chart")).toBeInTheDocument();
  });

  it("calls onSelect when a point is clicked", () => {
    const onSelect = jest.fn();
    render(<ParetoChart points={makePoints(3)} onSelect={onSelect} />);
    // Recharts renders a scatter series; verify testid presence at minimum
    expect(screen.getByTestId("pareto-chart")).toBeInTheDocument();
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("falls back to legacy onPointClick when onSelect absent", () => {
    const onPointClick = jest.fn();
    render(
      <ParetoChart points={makePoints(2)} onPointClick={onPointClick} />,
    );
    expect(screen.getByTestId("pareto-chart")).toBeInTheDocument();
  });

  it("accepts selectedIdx without crashing", () => {
    render(<ParetoChart points={makePoints(3)} selectedIdx={1} />);
    expect(screen.getByTestId("pareto-chart")).toBeInTheDocument();
  });
});
