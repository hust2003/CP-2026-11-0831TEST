# ThermaNexus data/ — 子系统设计规格

> 版本 1.1 · 2026-06-19 · 数据管线——补全类型转换、错误处理、K 策略说明
> 依赖：config/ + physics/ · 被依赖：forge/ + API 层 + scripts/

## 1. 模块结构与依赖

```
data/
├── __init__.py          # 导出 public API
├── weather.py           # 🔲 气象数据获取 + 平面辐照度（Open-Meteo API）
├── demand.py            # 🔲 热需求生成（1R1C 稳态逐时）
├── clustering.py        # 🔲 k-medoids 典型日选取 + 聚类权重
├── loader.py            # 🔲 外部文件读取（CSV/Parquet）
├── demand_source.py     # 🔲 DemandSource ABC + 3 实现
├── preprocessing.py     # 🔲 SCADA 数据清洗 + 验证
├── calibration.py       # 🔲 1R1C 参数最小二乘标定
└── pipeline.py          # 🔲 数据管线编排——产出 ModelInput
```

**依赖拓扑**：

```
config/ + physics/    ← 上游
         ↓
data/                 ← 依赖 config/ + physics/ + NumPy/pandas/scikit-learn
         ↓
forge/                ← import data/（k-medoids 复用，允许在架构拓扑中）
API 层 / scripts/     ← 调用 data/ 管线 + pipeline.assemble_model_input()
```

**架构规则**：
- data/ 不 import optimization/（R7）——数据通过 `ModelInput` 注入。`ModelInput` 定义于 `config/model_input.py`，data/ 从 config/ import 不违反 R7
- data/ 不 import control/ 或 api/
- `data/clustering.py` 保留 k-medoids——非可选路径（投资 LP 必需）。forge/clustering.py 从 data/ import 复用

## 2. weather.py — 气象数据

```python
from dataclasses import dataclass

@dataclass
class WeatherData:
    """逐时气象数据——weather.py 的统一输出。"""
    timestamps: list[datetime]
    T_out: np.ndarray           # [T] — 室外温度 [°C]
    GHI: np.ndarray             # [T] — 水平面总辐照度 [W/m²]
    DNI: np.ndarray | None      # [T] — 法向直射 [W/m²]，ERA5 可能缺失
    DHI: np.ndarray | None      # [T] — 散射 [W/m²]
    relative_humidity: np.ndarray  # [T]
    wind_speed: np.ndarray      # [T] — [m/s]
    ground_temp: np.ndarray     # [T] — 地温 [°C] (Kusuda 解析解或 Open-Meteo)


# --- Open-Meteo 获取（内部） ---
def _fetch_open_meteo(lat: float, lon: float, start: str, end: str) -> WeatherData:
    """调 Open-Meteo archive API → WeatherData。"""
    ...


# --- 辐照度转换 ---
def plane_irradiance_perez(
    GHI: np.ndarray, DNI: np.ndarray, DHI: np.ndarray,
    lat: float, timestamps, tilt: float, azimuth: float,
) -> np.ndarray:
    """Perez 1990——需 DNI + DHI 分量。冬季南/北向差异 5–8×。"""

def plane_irradiance_isotropic(
    GHI: np.ndarray, lat: float, timestamps, tilt: float, azimuth: float,
) -> np.ndarray:
    """各向同性天空——仅需 GHI。冬季高纬度偏差 15–20%。"""

def plane_irradiance_auto(
    GHI, DNI=None, DHI=None, **kwargs,
) -> np.ndarray:
    """自动选择：DNI/DHI 均可用 → Perez；否则 → isotropic + warning。"""


# --- 基础计算 ---
def degree_hours(T_out: np.ndarray, T_base: float = 18.0) -> np.ndarray:
    """采暖度时数 [°C·h] = max(0, T_base − T_out[t])。"""


# --- 缓存 ---
@lru_cache(maxsize=8)
def load_weather(lat: float, lon: float, year: int, season_start: str = "10-15", season_end: str = "04-15") -> WeatherData:
    """文件缓存 data/cache/{lat}_{lon}_{year}.parquet + LRU 内存加速。

    日期映射：year 参数指定采暖季起始年。若 season_start="10-15", season_end="04-15"，
    则获取 {year}-10-15 至 {year+1}-04-15 的逐时数据（跨年采暖季）。
    _fetch_open_meteo() 的 start/end 参数由此自动构造。
    """


def _season_date_range(year: int, season_start: str, season_end: str) -> tuple[str, str]:
    """将采暖季配置映射为 ISO 日期范围。
    season_start ≥ season_end → 跨年（北半球典型情况）：year-10-15 至 year+1-04-15。
    season_start < season_end → 同年：year-06-01 至 year-09-30（南半球或制冷季）。
    """
```

**设计要点**：
- `_fetch_open_meteo()` 私有——外部通过 `load_weather()` 访问（含缓存）
- 平面辐照度双模型共存（D36）：`plane_irradiance_auto()` 自动选择
- `WeatherData` 是纯数据 dataclass——被 `PhysicsDemandSource` 和其他模块消费

## 3. demand.py — 热需求生成

```python
def generate_demand_profiles(
    zones: list[ZoneConfig],
    T_out: np.ndarray,              # [T] — 逐时室外温度 [°C]
    I_solar: np.ndarray,            # [T] — 水平面太阳辐照度 [W/m²]
    I_solar_ori: dict[str, np.ndarray] | None = None,  # 朝向分解（可选）
    T_indoor: float = 20.0,
) -> dict[tuple[int, str], float]:
    """生成逐时逐区热需求。

    每 zone 遍历 building_archetypes → 调 Building1R1C.net_demand() → 聚合。
    朝向分解：I_solar_ori is not None → 分向计算太阳得热。

    Returns: {(t_idx, zone_id): demand_kw}
    """
```

**设计要点**：
- 接受 `zones: list[ZoneConfig]` 而非完整 `Config`（D37）——窄输入，清晰依赖
- 输出平 dict——格式转换在 `pipeline.py` 中完成
- 朝向分解通过 `I_solar_ori is not None` 自动判断，零分支开销

## 4. clustering.py — k-medoids 典型日选取

```python
def select_typical_days(
    demand: np.ndarray,        # shape (n_days, 24·|Z|) — 每日 24h 需求向量（扁平化所有 zone）
    n_clusters: int = 12,
) -> tuple[list[int], list[float]]:
    """k-medoids 典型日选取。

    Returns:
        medoid_indices: list[int] — 每 cluster 的代表日索引
        weights: list[float] — 每 cluster 归一化权重 (sum=1)
    """

def compute_cluster_weights(cluster_sizes: list[int]) -> list[float]:
    """Cluster 大小 → 归一化权重。sum(weights) = 1。"""
```

**设计要点**：
- 使用 `sklearn_extra.cluster.KMedoids`，metric="euclidean"
- 保留在 data/——非可选路径（D34：投资 LP 必需，不应放在可选包 forge/ 中）
- `forge/clustering.py` 从 `from thermanexus.data.clustering import select_typical_days` 复用
- data/ 通过 `__all__` 显式导出公共 API
- **`n_clusters` 默认值**：函数签名默认 `n_clusters=12`（纯采暖季典型日，约 151 天）。当 C13 跨典型日 SOC 递推激活时（投资 LP 需覆盖全年 365 天），调用方传入 `n_clusters=24`（采暖季 ~18 + 非采暖季 ~4 + 过渡季 ~2）。`select_typical_days()` 本身不感知 C13——K 值由调用方（`pipeline.py` 或 `scripts/run_all.py`）决定

## 5. loader.py + preprocessing.py — SCADA 数据

```python
# loader.py
def load_scada_csv(path: str) -> pd.DataFrame: ...
def load_scada_parquet(path: str) -> pd.DataFrame: ...

# preprocessing.py
def clean_scada_data(df: pd.DataFrame) -> pd.DataFrame:
    """去重、线性插值填缺失、3σ 异常值截断。"""

def validate_scada_schema(df: pd.DataFrame, expected_columns: list[str]) -> list[str]:
    """验证列名、类型、值范围。返回错误列表（空 = 通过）。
    expected_columns 参数化——适配不同 CABR 平台版本的数据格式差异。
    """
```

- `loader.py` 纯 I/O——零 thermanexus 依赖
- `preprocessing.py` 依赖 `loader.py`

## 6. demand_source.py — 需求源 ABC

```python
from abc import ABC, abstractmethod

class DemandSource(ABC):
    @abstractmethod
    def get_demand(
        self, timestamps: list[datetime], zones: list[ZoneConfig],
    ) -> dict[tuple[int, str], float]: ...


class PhysicsDemandSource(DemandSource):
    def __init__(self, weather_data: WeatherData): ...
    # get_demand() → 对每 zone 调 generate_demand_profiles()


class HistoricalDemandSource(DemandSource):
    def __init__(self, file_path: str): ...
    # get_demand() → load_scada → 插值到 timestamps


class HybridDemandSource(DemandSource):
    def __init__(self, file_path: str, prior_type: str = "residential_heavy"): ...
    # get_demand() → calibrate_building_params() → 标定参数 → 1R1C 计算需求
    # prior_type 从 ARCHETYPES 字典选择原型参数。设计取舍：字符串键比
    # 完整 BuildingParams 嵌入场景 JSON 更简洁，且避免参数重复。
```

**设计要点**：
- 构造与使用分离——构造时注入数据源依赖，`get_demand()` 签名统一
- `WeatherData` 预加载——`PhysicsDemandSource` 不需要直接调 API
- `HybridDemandSource` 内部调 `calibration.py`——标定后运行 1R1C
- `prior_type` 字符串键代替 `BuildingParams` 对象——场景 JSON 更简洁，原型参数集中在 `ARCHETYPES` 字典管理

## 7. calibration.py — 1R1C 参数标定

```python
def calibrate_building_params(
    T_out: np.ndarray,           # [T] — 逐时室外温度 [°C]
    I_solar: np.ndarray,         # [T] — 逐时太阳辐照度 [W/m²]
    Q_measured: np.ndarray,      # [T] — 逐时实测热负荷 [kW]
    prior: BuildingParams,       # 原型参数（先验）
    bounds: tuple[float, float] | None = None,  # U_wall, ach 相对倍数的 (lower, upper)
) -> BuildingParams:
    """有界约束线性最小二乘标定 U_wall 和 ach。

    scipy.optimize.lsq_linear。
    仅标定 U_wall 和 ach——其他 1R1C 参数从 prior 继承。
    默认 bounds=(0.5, 2.0)。

    可辨识性条件：
    - 需要 ≥72h 连续逐时数据——不满足时 raise ValueError("insufficient data: need ≥72h continuous hourly data")
    - 需要 ΔT ≥ 10°C（max(T_out) − min(T_out) ≥ 10°C）——不满足时 raise ValueError("insufficient temperature variation: ΔT < 10°C")
    - Q_measured 含 NaN 时 raise ValueError("Q_measured contains NaN")
    三项检查均在标定前执行，不满足则标定不可信——返回 prior 而非标定值会隐藏数据质量问题。
    """
```

## 8. pipeline.py — 数据管线编排

```python
from thermanexus.config import ModelInput

def assemble_model_input(
    config: Config,
    weather: WeatherData,
    demand_dict: dict[tuple[int, str], float],
    cluster_result: tuple[list[int], list[float]] | None = None,
    I_solar_ori: dict[str, np.ndarray] | None = None,
    electricity_price_profile: list[float] | None = None,
) -> ModelInput:
    """将 data/ 各模块的输出组装为 ModelInput。

    职责：
    1. demand_dict → demand ndarray [T, Z]
    2. 提取 zone_ids, source_ids, storage_ids 从 config
    3. 若 cluster_result 非空 → 投资 LP 模式，含 cluster_weights
    4. 若 electricity_price_profile 非空 → 逐时电价数组；否则广播 economic.electricity_price_CNY_per_MWh

    ModelInput 定义在 config/model_input.py——data/ 从 config/ import，不违反 R7。
    """
```

**设计要点**：
- `cluster_result is None` → `ModelInput.cluster_weights = None`（运行 LP 模式）
- `cluster_result` 非空 → 投资 LP 模式，含 weights（C13 依赖）
- `ModelInput` 定义于 `config/model_input.py`——所有包统一从 `thermanexus.config` import
- **electricity_price 类型转换**：`electricity_price_profile: list[float] | None`（来自 config JSON / EconomicParams）→ pipeline 内部转换为 `np.ndarray`（`np.array(profile, dtype=float)`）再赋值给 `ModelInput.electricity_price`。若 profile 为 None，则广播 `economic.electricity_price_CNY_per_MWh` 为长度为 |T| 的常数 ndarray。ModelInput 始终持有 ndarray——下层 optimization/ 无需感知配置层类型

## 9. TDD 测试策略

| 模块 | 测试数（预估） | 关键断言 |
|------|--------------|---------|
| `weather.py` | ~12 | `degree_hours ≥ 0`、夜间 `GHI=0`、Perez vs isotropic 在冬季差异 >10% |
| `demand.py` | ~10 | demand 维度 = |T|×|Z|、所有值 > 0、朝向分解启用后南向需求 < 北向 |
| `clustering.py` | ~8 | medoid 索引在有效范围、`sum(weights)≈1`、K=1 时 weight=1 |
| `loader.py` | ~5 | 读入 DataFrame 列名符合 schema |
| `demand_source.py` | ~8 | 三实现返回相同 shape、Hybrid 标定后 deviate prior < 50% |
| `calibration.py` | ~6 | 合成数据（已知 U_wall, ach 真值）→ 标定误差 < 5% |
| `preprocessing.py` | ~5 | 3σ 截断后异常值数 = 0、线性插值无 NaN |
| `pipeline.py` | ~6 | 投资 LP 模式 `cluster_weights` 非空、运行 LP 模式 `cluster_weights = None`、array shape 一致 |

**TDD 顺序**（对齐依赖拓扑）：
1. `weather.py`——零内部依赖
2. `loader.py`——零内部依赖（可与 weather 并行）
3. `demand.py`——依赖 physics + weather
4. `clustering.py`——依赖 demand（需要需求矩阵输入）
5. `preprocessing.py`——依赖 loader
6. `calibration.py`——依赖 preprocessing + physics
7. `demand_source.py`——依赖 demand + loader + calibration
8. `pipeline.py`——依赖 data/ 全部 + config/model_input.py

**覆盖率目标**：≥85%。

## 10. 关键决策记录

| # | 决策 | 选择 | DECISIONS.md |
|---|------|------|-------------|
| 1 | k-medoids 归属 | data/ 保留基础 k-medoids，forge/ 复用 | D34 |
| 2 | DemandSource 返回格式 | 平 dict `{(t, z): float}` | D35 |
| 3 | 平面辐照度模型 | Perez 1990 + 各向同性双模型，auto 选择 | D36 |
| 4 | demand.py 接口 | 接受 `list[ZoneConfig]` 而非 `Config` | D37 |
| 5 | 数据管线组装 | data/pipeline.py 编排 → ModelInput | — |
| 6 | 天气缓存策略 | 文件 parquet + 内存 LRU | — |

## 11. 依赖的推导文档

| # | 推导 | 支撑的模块 |
|---|------|----------|
| F1 | 气象数据模型 | `weather.py` |
| A1–A2 | 1R1C 建筑模型 + 原型参数 | `demand.py` |
| A5 🔲 | 1R1C 朝向分解 | `demand.py`（I_solar_ori 参数） |
| 03 | 两阶段分解 | `clustering.py`（k-medoids 典型日） |
| D5 🔲 | 建筑参数 LS 标定 | `calibration.py` |

---

*data/ 设计规格 · 版本 1.1 · 2026-06-19*
