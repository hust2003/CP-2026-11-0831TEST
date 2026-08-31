import { fetchCityMeta } from "../city-data";

/** 最小 RawCityMeta——weather/energy_prices/demographics 用哑值。 */
function makeRawMeta(extra: Record<string, unknown> = {}) {
  return {
    city: "西安",
    composer_version: "0.1.4",
    composed_at: "2026-08-02",
    random_seed: 42,
    climate_zone: "2",
    station_id: 57048,
    n_buildings: 10,
    n_roads: 3,
    n_landuse: 2,
    weather: {
      station_name: "西安",
      distance_km: 1.0,
      climate_zone: "2",
      monthly_normals: {
        temperature_day_avg: Array(12).fill(10),
        temperature_day_max: Array(12).fill(15),
        temperature_day_min: Array(12).fill(5),
        humidity_avg: Array(12).fill(60),
        solar_daily_sum: Array(12).fill(3),
        wind_speed_avg: Array(12).fill(2),
      },
      typical_year_288h: { dry_bulb_temperature: [] },
    },
    energy_prices: {
      electricity_tou_8760h: null,
      electricity_flat: 600,
      electricity_tou_ratio: 1.0,
      gas_price_CNY_per_MWh: 3500,
      coal_price_CNY_per_MWh: 900,
      biomass_price_CNY_per_MWh: null,
    },
    demographics: {
      province: "陕西",
      population_total: 13000000,
      population_urban: 10000000,
      built_up_area_km2: 900,
      heating_area_10k_m2: 44023.5,
      heating_area_residential_10k_m2: 30000,
      heating_area_public_10k_m2: 14023.5,
      population_density_per_km2: 1000,
      heating_capacity_mw: 22264,
      year_of_data: 2024,
    },
    validation_warnings: [],
    ...extra,
  };
}

describe("fetchCityMeta legacy_network", () => {
  it("maps raw legacy_network to camelCase LegacyNetworkSummary", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => makeRawMeta({
        legacy_network: {
          primary_pipes_km: 290.3,
          n_sources: 39,
          n_substations: 1943,
          coverage_pct: 84.8,
        },
      }),
    } as Response);

    const meta = await fetchCityMeta("西安");
    expect(meta.legacyNetwork).toEqual({
      primaryPipesKm: 290.3,
      nSources: 39,
      nSubstations: 1943,
      coveragePct: 84.8,
    });
  });

  it("leaves legacyNetwork undefined when absent", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => makeRawMeta(),
    } as Response);

    const meta = await fetchCityMeta("成都");
    expect(meta.legacyNetwork).toBeUndefined();
  });
});
