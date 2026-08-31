import { render, screen, waitFor } from "@testing-library/react";
import { ComparePanel } from "../ComparePanel";
import { runCompare } from "@/lib/api";
import { useAppStore } from "@/store/useAppStore";

jest.mock("@/lib/api", () => ({
  runCompare: jest.fn(),
}));

const mockedRun = runCompare as jest.MockedFunction<typeof runCompare>;

const COMPARE_RESULT = {
  scenarioId: "xian-001",
  routes: [
    {
      routeType: "large_network",
      status: "optimal",
      totalCostCNY: 1_500_000_000,
      totalEmissionTCO2: 500_000,
      solveTimeS: 2.5,
      reuseScore: 0.62,
      reuseBreakdown: { spatial: 0.9, temporal: 0.4, economic: 0.5 },
    },
    {
      routeType: "district",
      status: "optimal",
      totalCostCNY: 1_200_000_000,
      totalEmissionTCO2: 450_000,
      solveTimeS: 1.8,
      reuseScore: 0.55,
      reuseBreakdown: null,
    },
    {
      routeType: "distributed",
      status: "optimal",
      totalCostCNY: 1_800_000_000,
      totalEmissionTCO2: 300_000,
      solveTimeS: 1.2,
      reuseScore: 0.3,
      reuseBreakdown: null,
    },
  ],
  paretoFront: [
    {
      routeType: "large_network",
      status: "optimal",
      totalCostCNY: 1_500_000_000,
      totalEmissionTCO2: 500_000,
      solveTimeS: 2.5,
      reuseScore: 0.62,
      reuseBreakdown: null,
    },
    {
      routeType: "distributed",
      status: "optimal",
      totalCostCNY: 1_800_000_000,
      totalEmissionTCO2: 300_000,
      solveTimeS: 1.2,
      reuseScore: 0.3,
      reuseBreakdown: null,
    },
  ],
};

describe("ComparePanel", () => {
  beforeEach(() => {
    mockedRun.mockReset();
    mockedRun.mockResolvedValue(COMPARE_RESULT);
    useAppStore.setState({ scenarioId: "xian-001" });
  });

  it("renders current scenario + runs comparison", async () => {
    render(<ComparePanel />);
    expect(screen.getByText(/当前场景：xian-001/)).toBeInTheDocument();
    screen.getByRole("button", { name: /对比/ }).click();
    await waitFor(() => expect(screen.getByText("路线对比表")).toBeInTheDocument());
    expect(mockedRun).toHaveBeenCalledWith("xian-001");
  });

  it("surfaces API errors", async () => {
    mockedRun.mockRejectedValue(new Error("compare failed"));
    render(<ComparePanel />);
    screen.getByRole("button", { name: /对比/ }).click();
    await waitFor(() => expect(screen.getByText("compare failed")).toBeInTheDocument());
  });

  it("shows hint when no scenario selected", () => {
    useAppStore.setState({ scenarioId: null });
    render(<ComparePanel />);
    expect(screen.getByText(/请先选择场景/)).toBeInTheDocument();
  });
});
