import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { FinancialMetricsPanel } from "../FinancialMetricsPanel";
import { runFinancialAnalysis } from "@/lib/api";

jest.mock("@/lib/api", () => ({
  runFinancialAnalysis: jest.fn(),
}));

const mockedRun = runFinancialAnalysis as jest.MockedFunction<
  typeof runFinancialAnalysis
>;

/** 增量口径退化响应——CF0 ≥ 0（全正流）、回收期 0、IRR 无定义 + note 警示。 */
const DEGRADED_RESPONSE = {
  scenarioId: "xian-001",
  baselineScenarioId: "xian-legacy-001",
  caliber: "incremental" as const,
  discountRate: 0.05,
  horizonYears: 30,
  finance: { capex_cny: 50, opex_annual_cny: 20 },
  baselineFinance: { capex_cny: 60, opex_annual_cny: 30 },
  financials: {
    caliber: "incremental" as const,
    totalInvestmentCny: -10,
    annualNetCny: 10,
    npvCny: 143.7,
    irr: null,
    paybackYears: 0,
    discountedPaybackYears: 0,
    horizonYears: 30,
  },
  diagnosis: null,
  note: "增量口径退化：do-nothing 基线不忠实（1 区聚合、无既有源）",
};

describe("FinancialMetricsPanel", () => {
  beforeEach(() => {
    mockedRun.mockReset();
  });

  it("renders degraded-caliber warning bar from deep-analysis note", async () => {
    mockedRun.mockResolvedValue(DEGRADED_RESPONSE);
    render(<FinancialMetricsPanel financials={null} scenarioId="xian-001" />);

    fireEvent.click(screen.getByRole("button", { name: /深度分析/ }));

    await waitFor(() =>
      expect(screen.getByText(/增量口径退化/)).toBeInTheDocument(),
    );
  });

  it("shows all-revenue IRR hint when investment is negative and IRR undefined", async () => {
    mockedRun.mockResolvedValue(DEGRADED_RESPONSE);
    render(<FinancialMetricsPanel financials={null} scenarioId="xian-001" />);

    fireEvent.click(screen.getByRole("button", { name: /深度分析/ }));

    await waitFor(() =>
      expect(screen.getByText(/全收益流/)).toBeInTheDocument(),
    );
  });
});
