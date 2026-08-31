import { useAppStore } from "../useAppStore";
import { loadNetwork, computePareto, runValidationFlow } from "../asyncActions";
import { DEMO_NETWORK, DEMO_RESULT, DEMO_VALIDATION } from "../../lib/demo-data";

jest.mock("../../lib/api", () => ({
  fetchNetwork: jest.fn(),
  runPareto: jest.fn(),
  runValidation: jest.fn(),
}));

import * as api from "../../lib/api";

const mockedFetchNetwork = api.fetchNetwork as jest.Mock;
const mockedRunPareto = api.runPareto as jest.Mock;
const mockedRunValidation = api.runValidation as jest.Mock;

describe("asyncActions — real-API-first with synthetic fallback", () => {
  beforeEach(() => {
    useAppStore.getState().reset();
    jest.clearAllMocks();
  });

  it("loadNetwork stores the real result on success and clears error", async () => {
    mockedFetchNetwork.mockResolvedValue(DEMO_NETWORK);
    await loadNetwork("xian-001");
    expect(useAppStore.getState().network).toBe(DEMO_NETWORK);
    expect(useAppStore.getState().error).toBeNull();
  });

  it("loadNetwork falls back to demo data + error banner on failure", async () => {
    mockedFetchNetwork.mockRejectedValue(new Error("backend down"));
    await loadNetwork("xian-001");
    expect(useAppStore.getState().network).toBe(DEMO_NETWORK);
    expect(useAppStore.getState().error).toContain("管网拓扑失败");
  });

  it("computePareto maps snake_case wire points into camelCase", async () => {
    mockedRunPareto.mockResolvedValue({
      scenarioId: "s",
      nFiltered: 0,
      points: [
        { costCny: 100, emissionTco2: 50, capacities: {}, renewableShare: 0.5, lcohCnyPerMwh: 1 },
      ],
    });
    await computePareto("s", 7);
    expect(useAppStore.getState().paretoPoints[0]?.costCny).toBe(100);
    expect(useAppStore.getState().selectedParetoIdx).toBe(0);
  });

  it("computePareto falls back to demo pareto points on failure", async () => {
    mockedRunPareto.mockRejectedValue(new Error("timeout"));
    await computePareto("s", 7);
    expect(useAppStore.getState().paretoPoints.length).toBeGreaterThan(0);
    expect(useAppStore.getState().error).toContain("Pareto");
  });

  it("runValidationFlow stores demo validation when backend down", async () => {
    mockedRunValidation.mockRejectedValue(new Error("down"));
    await runValidationFlow("s");
    expect(useAppStore.getState().validationResult).toBe(DEMO_VALIDATION);
    expect(useAppStore.getState().error).toContain("极寒季验证失败");
  });
});
