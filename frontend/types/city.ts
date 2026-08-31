/** TypeScript type definitions for the city physical map module.

  Data sources:
  - ``{city}_meta.json`` — composer output, served from ``public/data/city/{city}/``
  - ``{city}.pmtiles`` — MVT vector tiles, feature.properties → BuildingProps
*/

// ============================================================================
// 1. City metadata — mirrors composer meta.json output
// ============================================================================

/** Monthly climate summary for one city. */
export interface ClimateProfile {
  /** Heating degree days (base 18°C). */
  hdd: number;
  /** Cooling degree days (base 26°C). */
  cdd: number;
  /** 12-month average temperatures in °C (index 0 = January). */
  monthlyTemps: number[];
}

/** Electricity price summary (derived from 8760h TOU prices by composer). */
export interface ElectricityPriceSummary {
  /** Annual average price in CNY/kWh. */
  avgCNYPerKWh: number;
  /** Peak price in CNY/kWh. */
  peakCNYPerKWh: number;
  /** Off-peak price in CNY/kWh. */
  offPeakCNYPerKWh: number;
}

/** 288-step (12 days x 24h) typical-year weather series in meta.json.
  Key names follow composer output (dry_bulb_temperature, solar_radiation,
  dew_point_temperature, direct_radiation, scattered_radiation, …). */
export type TypicalYearSeries = Record<string, number[]>;

/** Full weather profile embedded in meta.json (``weather`` key). */
export interface WeatherProfile {
  stationName: string;
  distanceKm: number;
  climateZone: string;
  /** 12-element monthly averages: temp, humidity, solar, wind. */
  monthlyNormals: {
    temperatureDayAvg: number[];
    humidityAvg: number[];
    solarDailySum: number[];
    windSpeedAvg: number[];
  };
  typicalYear288h: TypicalYearSeries;
}

/** Energy prices embedded in meta.json (``energy_prices`` key). */
export interface EnergyPrices {
  electricityFlat: number;
  electricityTouRatio: number;
  gasPriceCNYPerMWh: number;
  coalPriceCNYPerMWh: number | null;
  biomassPriceCNYPerMWh: number | null;
}

/** Demographics embedded in meta.json (``demographics`` key). */
export interface Demographics {
  province: string;
  populationTotal: number;
  populationUrban: number;
  builtUpAreaKm2: number;
  /** Total heating area in 万m². */
  heatingArea10kM2: number;
  heatingAreaResidential10kM2: number;
  heatingAreaPublic10kM2: number;
  populationDensityPerKm2: number;
  heatingCapacityMw: number;
  yearOfData: number;
}

/** OPTICS zone partition summary embedded in meta.json (``zone_partition`` key). */
export interface ZonePartition {
  nZones: number;
  method: string;
  params: {
    minSamples: number;
    xi: number;
    maxEps: number;
    maxZones: number;
  };
}

/** Legacy 存量供热资产摘要（composer legacy_network 字段的缩减视图）。
  存在即表示该城市有 legacy 资产——驱动「既有管网」图层开关显隐。 */
export interface LegacyNetworkSummary {
  /** 一级管网总长 (km)。 */
  primaryPipesKm: number;
  /** 既有热源 (zone×tech) 条目数。 */
  nSources: number;
  /** 换热站数量。 */
  nSubstations: number;
  /** 供热面积 / 总建筑面积（0–100，%。null = 无供热面积信息）。 */
  coveragePct: number | null;
}

/** Hover/click 负载——判别联合：建筑 / 既有热源 / 换热站。 */
export type CityHoverInfo =
  | { kind: "building"; props: MvtBuildingProps; buildingType: BuildingType }
  | { kind: "source"; zoneId: number; technology: string; capacityMw: number }
  | { kind: "substation"; zoneId: number; capacityMw: number };

/** City-level metadata loaded from ``data/city/{city}/{city}_meta.json``.
  Mirrors the full composer meta.json shape (reduced view used by WeatherContext
  is ``climate`` + ``electricityPrice``; the rest is available under the named keys). */
export interface CityMeta {
  cityName: string;
  composerVersion: string;
  composedAt: string;
  climateZone: string;
  stationId: number;
  nBuildings: number;
  nRoads: number;
  nLanduse: number;
  /** Population in ten-thousands (万) — derived from demographics.populationTotal. */
  populationWan: number;
  /** Total heated floor area in ten-thousand m² (万m²). */
  totalFloorAreaWanM2: number;
  climate: ClimateProfile;
  electricityPrice: ElectricityPriceSummary;
  weather: WeatherProfile;
  energyPrices: EnergyPrices;
  demographics: Demographics;
  /** Present only when compose ran with n_zones > 1. */
  zonePartition?: ZonePartition;
  /** Per-zone aggregate stats — present when n_zones > 1 and composer wrote them. */
  zoneStats?: ZoneStat[];
  /** 存在且非 undefined 时该城市有 legacy 存量资产（composer legacy_network）。 */
  legacyNetwork?: LegacyNetworkSummary;
  validationWarnings: string[];
}

// ============================================================================
// 2. Building properties — MVT feature.properties shape
// ============================================================================

/** Building type classification. Mirrors composer building_factory output. */
export type BuildingType = "residential" | "commercial" | "industrial" | "public";

/** building_type_idx → BuildingType. Mirrors composer/building_factory.py 的类型枚举序。 */
export const BUILDING_TYPE_INDEX: Record<number, BuildingType> = {
  0: "residential",
  1: "commercial",
  2: "industrial",
  3: "public",
};

/** BuildingType → building_type_idx（BUILDING_TYPE_INDEX 的反向映射，过滤/着色共用）。 */
export const BUILDING_TYPE_TO_IDX: Record<BuildingType, number> = {
  residential: 0,
  commercial: 1,
  industrial: 2,
  public: 3,
};

/** BuildingType → 中文标签（tooltip/表格/图例共用，避免多处复制）。 */
export const BUILDING_TYPE_LABELS: Record<BuildingType, string> = {
  residential: "住宅",
  commercial: "商业",
  industrial: "工业",
  public: "公共",
};

/** Per-building properties **as actually stored in the pmtiles MVT** (snake_case,
  verified against 西安.pmtiles + gpkg). 富属性（era_idx/nFloors/uWall/
  floorArea/isHeated）自 2026-08-02 起由 composer 白名单写出 + 回填脚本
  （scripts/backfill-city-building-attrs.py）补入全部已 compose 城市；
  旧瓦片可能缺这些可选字段——消费方一律用 coalesce/可选访问。 */
export interface MvtBuildingProps {
  building_id: number;
  /** 0=residential 1=commercial 2=industrial 3=public（见 BUILDING_TYPE_INDEX）。 */
  building_type_idx: number;
  zone_id: number;
  /** 建筑高度（m）。西安 543k 栋中仅 5 栋为 null。 */
  height_m: number | null;
  height_var: number | null;
  /** 数据来源："gba" | "osm_transfer"。 */
  source: string;
  gba_id: string | null;
  /** 建造年代档位（composer era_idx）：见 {@link ERA_LABELS}。 */
  era_idx?: number;
  /** 楼层数（gba_reader 由 height_m/3 推导，clip [1,50]；缺高度=1）。 */
  n_floors?: number;
  /** 外墙 U 值 W/(m²·K)（GB 50736 基础值；西安/济南原 ±10% 噪声不可恢复）。 */
  U_wall_W_per_m2K?: number;
  /** 总建筑面积（m²）。 */
  floor_area_m2?: number;
  /** 是否接入集中供热。 */
  is_heated?: boolean;
  // 逐栋热工/末端/时段/水力学参数（2026-08-10 spec Tier 1；gpkg_writer
  // _BUILDING_COLUMNS_FRONTEND 全量列，tile.py 无属性过滤会全量进 pmtiles）。
  // 老城市瓦片无这些列——消费方一律可选访问，缺失不显示。
  /** 末端类型："radiator" | "floor_heating" | "warm_air" | "radiant_panel"。 */
  terminal_type?: string;
  /** 设计供回水温度（"95/70" 形式字符串）。 */
  design_supply_return_C?: string;
  /** 散热器幂律指数 b。 */
  radiator_exp_b?: number;
  /** 室内设计温度 [°C]。 */
  tn_C?: number;
  /** 热容 kJ/(m²·K)。 */
  thermal_mass_kJ_per_m2K?: number;
  /** 内热 W/m²。 */
  internal_gains_W_per_m2?: number;
  /** 作息类型（occupancy/DHW 曲线重建用）。 */
  schedule_type?: string;
  /** "existing" | "planned"——现状建筑 / 规划建筑。 */
  existing_or_planned?: string;
  /** 是否供应生活热水（工业 False）。 */
  has_dhw?: boolean;
  /** 居住/使用人数（DHW 的 m 值）。 */
  persons?: number;
}

/** era_idx → 年代标签（Legend/侧边栏共用）。 */
export const ERA_LABELS: Record<number, string> = {
  0: "1980 前",
  1: "1980–2000",
  2: "2001–2015",
  3: "2015 后",
};

/** era_idx → 年代区间 [start, end]（年代滑块 → idx 集合映射用）。 */
export const ERA_YEAR_RANGES: ReadonlyArray<readonly [number, number]> = [
  [-Infinity, 1979],
  [1980, 2000],
  [2001, 2015],
  [2016, Infinity],
];

/** era_idx → 色（按年代着色 + 图例共用，避免两处漂移）。 */
export const ERA_HEX: Record<number, string> = {
  0: "#8a5a44",
  1: "#c47a3a",
  2: "#d9a441",
  3: "#b6c97a",
};

/** 富属性版建筑属性——与 MVT 不符（瓦片无 era/nFloors 等字段），保留仅供
  未来 composer 加列后使用；当前 UI 一律用 {@link MvtBuildingProps}。 */
export interface BuildingProps {
  buildingType: BuildingType;
  /** Construction era label, e.g. "1960-1980" or "post-2010". */
  era: string;
  /** Number of floors above ground. */
  nFloors: number;
  /** Total floor area in m². */
  floorArea: number;
  /** Wall U-value in W/(m²·K). */
  uWall: number;
  /** Roof U-value in W/(m²·K). */
  uRoof: number;
  /** Solar heat gain coefficient (0–1). */
  shgc: number;
  /** Air changes per hour. */
  ach: number;
  /** Whether the building is connected to the district heating network. */
  isHeated: boolean;
  /** OPTICS-assigned zone id (0-based). Present for multi-zone composes. */
  zoneId: number;
  // 逐栋热工/末端/时段/水力学参数（2026-08-10 spec Tier 1，与 gpkg 列同名——
  // 详情卡片消费方按此名读取，缺失不显示；见 MvtBuildingProps 同名注释）。
  terminal_type?: string;
  design_supply_return_C?: string;
  radiator_exp_b?: number;
  tn_C?: number;
  thermal_mass_kJ_per_m2K?: number;
  internal_gains_W_per_m2?: number;
  schedule_type?: string;
  existing_or_planned?: string;
  has_dhw?: boolean;
  persons?: number;
}

// ============================================================================
// 3. City list — index of all composed cities
// ============================================================================

/** Summary entry for the city selector dropdown. */
export interface CitySummary {
  name: string;
  populationWan: number;
  totalFloorAreaWanM2: number;
  tileCount: number;
}

// ============================================================================
// 4. Zone statistics — per-zone aggregate stats for the compose overview
// ============================================================================

/** Aggregate statistics for one OPTICS zone. */
export interface ZoneStat {
  zoneId: number;
  buildingCount: number;
  /** Mean wall U-value (W/(m²·K)). null when the zone has no buildings. */
  avgUWall: number | null;
  /** Mean floor count. null when the zone has no buildings. */
  avgFloors: number | null;
  totalFloorAreaM2: number;
  /** Zone centroid longitude (WGS84). */
  centroidLon: number;
  /** Zone centroid latitude (WGS84). */
  centroidLat: number;
}

// ============================================================================
// 5. View & filter state — shared across ControlPanel, DeckGLMap, Legend
// ============================================================================

/** Coloring dimension selected by the user. */
export type ColorByMode =
  | "buildingType"
  | "era"
  | "nFloors"
  | "uWall"
  | "floorArea"
  | "zone";

/** 2D/3D view mode. */
export type ViewMode = "2d" | "3d";

/** Filter state for building-layer display (polygons/centroids/2D-3D view). */
export interface FilterState {
  /** Enabled building types. Empty array = show all. */
  typeFilter: BuildingType[];
  /** Era range [startYear, endYear] for slider. */
  eraRange: [number, number];
  /** Color buildings by this dimension. */
  colorBy: ColorByMode;
  /** Show only heated buildings. */
  heatedOnly: boolean;
  /** Toggle the roads layer (road_network → 'roads' source-layer). */
  showRoads: boolean;
  /** Toggle the land-use layer (land_use → 'landuse' source-layer). */
  showLandUse: boolean;
  /** Toggle the legacy existing-asset layers (primary pipes / sources / substations). */
  showLegacy: boolean;
  /** Show building polygons (fill / fill-extrusion / outline layers). */
  showBuildingPolygons: boolean;
  /** Show building centroids (point layer — thermasim's per-building units). */
  showBuildingCentroids: boolean;
}
