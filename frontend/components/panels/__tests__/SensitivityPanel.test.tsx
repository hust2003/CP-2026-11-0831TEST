import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { SensitivityPanel } from "../SensitivityPanel";
import { runSensitivity } from "@/lib/api";
import { useAppStore } from "@/store/useAppStore";

jest.mock("@/lib/api", () => ({
  runSensitivity: jest.fn(),
}));

const mockedRun = runSensitivity as jest.MockedFunction<typeof runSensitivity>;

const SWEEP_RESULT = {
  param: "economic.discount_rate",
  values: [0.05, 0.06],
  results: [
    {
      value: 0.05,
      costCny: 1_000_000_000,
      emissionTco2: 5_000,
      status: "optimal",
      financials: {
        caliber: "full" as const,
        totalInvestmentCny: 5e9,
        annualNetCny: -1e9,
        npvCny: -2e10,
        irr: null,
        paybackYears: null,
        discountedPaybackYears: null,
        horizonYears: 30,
      },
    },
    {
      value: 0.06,
      costCny: 1_100_000_000,
      emissionTco2: 4_800,
      status: "optimal",
      financials: null,
    },
  ],
};

describe("SensitivityPanel", () => {
  beforeEach(() => {
    mockedRun.mockReset();
    mockedRun.mockResolvedValue(SWEEP_RESULT);
    useAppStore.setState({ scenarioId: "xian-001" });
  });

  it("runs a sweep with global scenario", async () => {
    render(<SensitivityPanel />);
    expect(screen.getByText(/当前场景：xian-001/)).toBeInTheDocument();
    const btn = screen.getByRole("button", { name: /敏感性/ });
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "0.05,0.06" } });
    btn.click();
    await waitFor(() =>
      expect(screen.getByTestId("sensitivity-chart")).toBeInTheDocument(),
    );
    expect(mockedRun).toHaveBeenCalledWith(
      "xian-001",
      "economic.discount_rate",
      [0.05, 0.06],
    );
  });

  it("shows error when values input is empty", async () => {
    render(<SensitivityPanel />);
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "" } });
    screen.getByRole("button", { name: /敏感性/ }).click();
    await waitFor(() =>
      expect(screen.getByText(/请输入至少一个参数取值/)).toBeInTheDocument(),
    );
    expect(mockedRun).not.toHaveBeenCalled();
  });

  it("surfaces API errors", async () => {
    mockedRun.mockRejectedValue(new Error("sweep failed"));
    render(<SensitivityPanel />);
    screen.getByRole("button", { name: /敏感性/ }).click();
    await waitFor(() => expect(screen.getByText("sweep failed")).toBeInTheDocument());
  });

  it("shows hint when no scenario selected", () => {
    useAppStore.setState({ scenarioId: null });
    render(<SensitivityPanel />);
    expect(screen.getByText(/请先选择场景/)).toBeInTheDocument();
  });
});
