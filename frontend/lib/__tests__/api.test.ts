import { runOperation, runPareto, runSensitivity, streamHydraulic } from "../api";
import type { HydraulicStreamEvent } from "@/types/scenario";

describe("lib/api — heavy endpoints", () => {
  const originalFetch = global.fetch;

  afterEach(() => {
    global.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it("runPareto maps snake_case wire → camelCase ParetoPoint", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        scenario_id: "xian-001",
        n_filtered: 2,
        points: [
          {
            cost_cny: 1.672e9,
            emission_tco2: 211452,
            capacities: { biomass_boiler: { "0": 270 } },
            renewable_share: 0.8,
            lcoh_cny_per_mwh: 372.1,
          },
        ],
      }),
    } as Response);

    const out = await runPareto("xian-001", 7);
    expect(out.scenarioId).toBe("xian-001");
    expect(out.nFiltered).toBe(2);
    expect(out.points[0]).toEqual({
      costCny: 1.672e9,
      emissionTco2: 211452,
      capacities: { biomass_boiler: { "0": 270 } },
      renewableShare: 0.8,
      lcohCnyPerMwh: 372.1,
    });

    const call = (global.fetch as jest.Mock).mock.calls[0];
    expect(call[0]).toContain("/pareto");
    expect(JSON.parse(call[1].body)).toEqual({
      scenario_id: "xian-001",
      n_points: 7,
    });
  });

  it("streamHydraulic parses NDJSON lines and dispatches events", async () => {
    const lines = [
      { type: "start", scenarioId: "s", pipeCount: 6, elapsedS: 0.1 },
      {
        type: "iteration",
        iteration: 0,
        solveTimeS: 2.9,
        pipes: [],
        isFeasible: false,
        elapsedS: 3.0,
      },
      {
        type: "done",
        isFeasible: true,
        totalPumpPowerKw: 12,
        criticalPath: ["a"],
        iterations: 1,
        requiredPumpHeadBar: 8.1,
        maxVelocityMS: 1.2,
        minNodePressureObservedBar: 2.1,
        totalHeatLossKw: 99.4,
        minReturnTempC: 44.0,
        residual: 0.0002,
        elapsedS: 6.0,
      },
    ];
    const encoder = new TextEncoder();
    const stream = new ReadableStream({
      start(controller) {
        for (const l of lines) {
          controller.enqueue(encoder.encode(JSON.stringify(l) + "\n"));
        }
        controller.close();
      },
    });
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      body: stream,
    } as unknown as Response);

    const events: HydraulicStreamEvent[] = [];
    await streamHydraulic("s", { onEvent: (e) => events.push(e) });

    expect(events.map((e) => e.type)).toEqual(["start", "iteration", "done"]);
    const iter = events[1];
    if (iter?.type === "iteration") {
      expect(iter.iteration).toBe(0);
      expect(iter.isFeasible).toBe(false);
    }
    const done = events[2];
    if (done?.type === "done") {
      expect(done.isFeasible).toBe(true);
      expect(done.iterations).toBe(1);
    }
  });

  it("runSensitivity posts camelCase body and returns camelCase response", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        param: "economic.discount_rate",
        values: [0.05, 0.06],
        results: [
          { value: 0.05, costCny: 1e9, emissionTco2: 5000, status: "optimal" },
        ],
      }),
    } as Response);

    const out = await runSensitivity(
      "xian-001",
      "economic.discount_rate",
      [0.05, 0.06],
    );
    expect(out.param).toBe("economic.discount_rate");
    expect(out.results[0]).toEqual({
      value: 0.05,
      costCny: 1e9,
      emissionTco2: 5000,
      status: "optimal",
    });

    const call = (global.fetch as jest.Mock).mock.calls[0];
    expect(call[0]).toContain("/sensitivity");
    expect(JSON.parse(call[1].body)).toEqual({
      scenarioId: "xian-001",
      param: "economic.discount_rate",
      values: [0.05, 0.06],
    });
  });
});

describe("lib/api — runOperation (S11 energy flow)", () => {
  const originalFetch = global.fetch;

  afterEach(() => {
    global.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it("POSTs /operation with scenario_id and returns camelCase OperationResult", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        scenario_id: "virtual-small-001",
        status: "optimal",
        solver_time_s: 82.4,
        season_hours: 3500,
        total_supply_mwh: 4134327.1,
        total_demand_mwh: 4063638.9,
        max_hourly_balance_mwh: 0.5,
        supply_by_source: { coal_chp: 4062221.0 },
        demand_by_zone: { "0": 623815.6 },
        hourly_balance: [0.1],
        demand: [[1.0]],
        zone_ids: ["0"],
        timestep_labels: ["0"],
        flows: [{ source: "coal_chp", target: "0", value: 100 }],
        comfort_violation_hours: 0,
        slack_report: null,
        energyFlow: {
          sources: { coal_chp: { "0": 4134327.1 } },
          demand: { "0": 4063638.9 },
          pipes: {
            "0": {
              from: "0",
              to: "1",
              plusMwh: 51223.5,
              minusMwh: 47576.1,
              lossMwh: 152.3,
              pumpElecMwh: 241.8,
            },
          },
          substationLoss: {},
          storage: {},
          totals: {
            sourceMwh: 4134327.1,
            demandMwh: 4063638.9,
            pipeLossMwh: 1743.0,
            substationLossMwh: 0,
            storageNetMwh: -68945.2,
            storageChargeMwh: 384869.6,
            storageDischargeMwh: 315924.3,
            pumpElecMwh: 2303.4,
            residualMwh: -5.9e-9,
          },
          conservation: { balanced: true, residualMwh: -5.9e-9 },
        },
        pipeCapexCny: 5.7e6,
        pumpCostCny: 1.2e5,
      }),
    } as Response);

    const out = await runOperation("virtual-small-001");
    expect(out.status).toBe("optimal");
    expect(out.energyFlow).not.toBeNull();
    expect(out.energyFlow!.totals.sourceMwh).toBeCloseTo(4134327.1);
    expect(out.energyFlow!.pipes["0"]!.from).toBe("0");
    expect(out.energyFlow!.pipes["0"]!.to).toBe("1");
    expect(out.energyFlow!.pipes["0"]!.pumpElecMwh).toBeCloseTo(241.8);
    expect(out.energyFlow!.conservation.balanced).toBe(true);
    expect(out.pipeCapexCny).toBeCloseTo(5.7e6);
    expect(out.pumpCostCny).toBeCloseTo(1.2e5);

    const call = (global.fetch as jest.Mock).mock.calls[0];
    expect(call[0]).toContain("/operation");
    expect(JSON.parse(call[1].body)).toEqual({
      scenario_id: "virtual-small-001",
    });
  });
});
