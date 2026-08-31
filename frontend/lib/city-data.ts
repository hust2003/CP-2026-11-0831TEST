/** Static data access for the city map module.

  All data lives under ``public/data/`` (symlinked to ``data/composed/``) as
  static files served by Next.js.  No backend API calls — these are plain
  ``fetch()`` to static JSON / pmtiles.  Map components read the pmtiles via
  maplibre's native PMTiles protocol (see CityMap.tsx / MapCanvas.tsx).

  Composer emits **snake_case** JSON (``n_buildings``, ``weather.monthly_normals``,
  etc.).  The rest of the frontend consumes a **camelCase** reduced view
  (``CityMeta``).  ``fetchCityMeta`` is the single boundary that transforms
  the raw shape — components never see snake_case keys.
*/

import yaml from "js-yaml";
import type { CityMeta, CitySummary } from "@/types/city";

/** Base path for static city data files. */
const DATA_BASE = "/data/city";

// ---------------------------------------------------------------------------
// Raw composer output shape (snake_case) — only the fields we read.
// ---------------------------------------------------------------------------

interface RawMonthlyNormals {
  temperature_day_avg: number[];
  temperature_day_max: number[];
  temperature_day_min: number[];
  humidity_avg: number[];
  solar_daily_sum: number[];
  wind_speed_avg: number[];
}

interface RawWeather {
  station_name: string;
  distance_km: number;
  climate_zone: string;
  monthly_normals: RawMonthlyNormals;
  typical_year_288h: Record<string, number[]>;
}

interface RawEnergyPrices {
  electricity_tou_8760h: number[] | null;
  electricity_flat: number;
  electricity_tou_ratio: number;
  gas_price_CNY_per_MWh: number;
  coal_price_CNY_per_MWh: number | null;
  biomass_price_CNY_per_MWh: number | null;
}

interface RawDemographics {
  province: string;
  population_total: number;
  population_urban: number;
  built_up_area_km2: number;
  heating_area_10k_m2: number;
  heating_area_residential_10k_m2: number;
  heating_area_public_10k_m2: number;
  population_density_per_km2: number;
  heating_capacity_mw: number;
  year_of_data: number;
}

interface RawZonePartition {
  n_zones: number;
  method: string;
  params: { min_samples: number; xi: number; max_eps: number; max_zones: number };
}

interface RawZoneStat {
  zone_id: number;
  building_count: number;
  avg_u_wall: number | null;
  avg_floors: number | null;
  total_floor_area_m2: number;
  centroid_lon: number;
  centroid_lat: number;
}

interface RawLegacyNetwork {
  primary_pipes_km: number;
  n_sources: number;
  n_substations: number;
  coverage_pct: number | null;
}

interface RawCityMeta {
  city: string;
  composer_version: string;
  composed_at: string;
  random_seed: number;
  climate_zone: string;
  station_id: number;
  n_buildings: number;
  n_roads: number;
  n_landuse: number;
  weather: RawWeather;
  energy_prices: RawEnergyPrices;
  demographics: RawDemographics;
  validation_warnings: string[];
  zone_partition?: RawZonePartition;
  zone_stats?: RawZoneStat[];
  legacy_network?: RawLegacyNetwork;
}

// ---------------------------------------------------------------------------
// Transform — snake_case raw → camelCase reduced view
// ---------------------------------------------------------------------------

const DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];

/** Approximate heating/cooling degree days from 12 monthly mean temperatures.
  Uses the standard monthly method: HDD base 18°C, CDD base 26°C. */
function computeDegreeDays(monthlyTemps: number[]): { hdd: number; cdd: number } {
  let hdd = 0;
  let cdd = 0;
  for (let i = 0; i < 12; i++) {
    const t = monthlyTemps[i]!;
    if (t < 18) hdd += (18 - t) * DAYS_IN_MONTH[i]!;
    if (t > 26) cdd += (t - 26) * DAYS_IN_MONTH[i]!;
  }
  return { hdd: Math.round(hdd), cdd: Math.round(cdd) };
}

/** Derive avg/peak/off-peak electricity prices (CNY/kWh) from the 8760h TOU
  series when available, otherwise fall back to the flat price. */
function deriveElectricityPrices(ep: RawEnergyPrices) {
  const kwh = 1000; // composer stores CNY/MWh
  const series = ep.electricity_tou_8760h;
  if (series && series.length > 0) {
    const sum = series.reduce((a, b) => a + b, 0);
    const avg = sum / series.length / kwh;
    const peak = Math.max(...series) / kwh;
    const offPeak = Math.min(...series) / kwh;
    return { avgCNYPerKWh: avg, peakCNYPerKWh: peak, offPeakCNYPerKWh: offPeak };
  }
  const flat = ep.electricity_flat / kwh;
  return { avgCNYPerKWh: flat, peakCNYPerKWh: flat, offPeakCNYPerKWh: flat };
}

function transformCityMeta(raw: RawCityMeta): CityMeta {
  const monthlyTemps = raw.weather.monthly_normals.temperature_day_avg;
  const { hdd, cdd } = computeDegreeDays(monthlyTemps);
  const electricityPrice = deriveElectricityPrices(raw.energy_prices);

  return {
    cityName: raw.city,
    composerVersion: raw.composer_version,
    composedAt: raw.composed_at,
    climateZone: raw.climate_zone,
    stationId: raw.station_id,
    nBuildings: raw.n_buildings,
    nRoads: raw.n_roads,
    nLanduse: raw.n_landuse,
    populationWan: Math.round((raw.demographics.population_total / 10000) * 10) / 10,
    totalFloorAreaWanM2: raw.demographics.heating_area_10k_m2,
    climate: { hdd, cdd, monthlyTemps },
    electricityPrice,
    weather: {
      stationName: raw.weather.station_name,
      distanceKm: raw.weather.distance_km,
      climateZone: raw.weather.climate_zone,
      monthlyNormals: {
        temperatureDayAvg: raw.weather.monthly_normals.temperature_day_avg,
        humidityAvg: raw.weather.monthly_normals.humidity_avg,
        solarDailySum: raw.weather.monthly_normals.solar_daily_sum,
        windSpeedAvg: raw.weather.monthly_normals.wind_speed_avg,
      },
      typicalYear288h: raw.weather.typical_year_288h as Record<string, number[]>,
    },
    energyPrices: {
      electricityFlat: raw.energy_prices.electricity_flat,
      electricityTouRatio: raw.energy_prices.electricity_tou_ratio,
      gasPriceCNYPerMWh: raw.energy_prices.gas_price_CNY_per_MWh,
      coalPriceCNYPerMWh: raw.energy_prices.coal_price_CNY_per_MWh,
      biomassPriceCNYPerMWh: raw.energy_prices.biomass_price_CNY_per_MWh,
    },
    demographics: {
      province: raw.demographics.province,
      populationTotal: raw.demographics.population_total,
      populationUrban: raw.demographics.population_urban,
      builtUpAreaKm2: raw.demographics.built_up_area_km2,
      heatingArea10kM2: raw.demographics.heating_area_10k_m2,
      heatingAreaResidential10kM2: raw.demographics.heating_area_residential_10k_m2,
      heatingAreaPublic10kM2: raw.demographics.heating_area_public_10k_m2,
      populationDensityPerKm2: raw.demographics.population_density_per_km2,
      heatingCapacityMw: raw.demographics.heating_capacity_mw,
      yearOfData: raw.demographics.year_of_data,
    },
    zonePartition: raw.zone_partition
      ? {
          nZones: raw.zone_partition.n_zones,
          method: raw.zone_partition.method,
          params: {
            minSamples: raw.zone_partition.params.min_samples,
            xi: raw.zone_partition.params.xi,
            maxEps: raw.zone_partition.params.max_eps,
            maxZones: raw.zone_partition.params.max_zones,
          },
        }
      : undefined,
    zoneStats: raw.zone_stats
      ? raw.zone_stats.map((s) => ({
          zoneId: s.zone_id,
          buildingCount: s.building_count,
          avgUWall: s.avg_u_wall,
          avgFloors: s.avg_floors,
          totalFloorAreaM2: s.total_floor_area_m2,
          centroidLon: s.centroid_lon,
          centroidLat: s.centroid_lat,
        }))
      : undefined,
    legacyNetwork: raw.legacy_network
      ? {
          primaryPipesKm: raw.legacy_network.primary_pipes_km,
          nSources: raw.legacy_network.n_sources,
          nSubstations: raw.legacy_network.n_substations,
          coveragePct: raw.legacy_network.coverage_pct,
        }
      : undefined,
    validationWarnings: raw.validation_warnings,
  };
}

/** Fetch city metadata from ``/data/city/{city}/{city}_meta.json``.
  Returns the camelCase reduced ``CityMeta`` view (raw snake_case is transformed
  internally — callers never see composer's key names). */
export async function fetchCityMeta(city: string): Promise<CityMeta> {
  const res = await fetch(
    `${DATA_BASE}/${encodeURIComponent(city)}/${encodeURIComponent(city)}_meta.json`,
  );
  if (!res.ok) {
    throw new Error(`City meta not found: ${city} (HTTP ${res.status})`);
  }
  const raw = (await res.json()) as RawCityMeta;
  return transformCityMeta(raw);
}

/** Fetch the city display whitelist from ``public/cities.yaml``.
  The YAML is the source of truth for which cities appear in the selector.
  Returns an empty array if the file does not exist. */
export async function fetchCitySummaries(): Promise<CitySummary[]> {
  const res = await fetch(`/cities.yaml`);
  if (!res.ok) {
    if (res.status === 404) return [];
    throw new Error(`Failed to load city list (HTTP ${res.status})`);
  }
  const text = await res.text();
  const data = yaml.load(text) as { cities?: CitySummary[] } | null;
  if (!data || !Array.isArray(data.cities)) {
    throw new Error("cities.yaml: missing or invalid `cities` key");
  }
  return data.cities;
}

/** Return the public URL path for a city's pmtiles file. */
export function getPmtilesUrl(city: string): string {
  return `${DATA_BASE}/${encodeURIComponent(city)}/${encodeURIComponent(city)}.pmtiles`;
}

/** Hard-coded city name → pinyin initial mapping for city search.
  Only 7 cities — no need for a pinyin library. */
const CITY_PINYIN: Record<string, string> = {
  沈阳: "sy",
  西安: "xa",
  济南: "jn",
  乌海: "wh",
  酒泉: "jq",
  武汉: "wh",
  成都: "cd",
};

/** Check whether a city name matches a search query.
  Supports Chinese substring match and pinyin initial match. */
export function cityMatchesQuery(cityName: string, query: string): boolean {
  const q = query.toLowerCase().trim();
  if (!q) return true;
  // Chinese substring match
  if (cityName.includes(q)) return true;
  // Pinyin initial match (e.g. "xa" → "西安", "jn" → "济南")
  const pinyin = CITY_PINYIN[cityName];
  if (pinyin && pinyin.includes(q)) return true;
  return false;
}
