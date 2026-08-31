# ThermaNexus forge/ — 子系统设计规格

> 版本 1.0 · 2026-06-19 · 离散决策引擎（MILP / 启发式 / 规则 / GIS）
> 依赖：config/ + physics/ + data/ · 被依赖：API 层 + scripts/（可选管线）

## 1. 模块结构与依赖

```
forge/
├── __init__.py               # 导出 public API + re-export data.clustering
├── topology_candidate.py     # 🔲 Delaunay 三角化 + GIS 过滤 + OSM 道路路径（~80 行）
├── topology_steiner.py       # 🔲 Steiner MILP 拓扑选择（~120 行）
├── siting_source.py          # 🔲 热源站选址 MILP（~80 行）
├── siting_substation.py      # 🔲 热力站 MST 枚举（~50 行）
├── siting_storage.py         # 🔲 储热站 GIS 叠加（~30 行）
├── clustering.py             # 🔲 OPTICS 空间分区 + 密度系数（~120 行）
├── classification.py         # 🔲 多范式规则引擎（~60 行）
├── pipe_sizing.py            # 🔲 离散管径枚举（~100 行）
└── diagnostics.py            # 🔲 HI + 聚合误差审计 + Leiden（~180 行）
```

**内部依赖规则**：
- 模块间**不直接 import 兄弟模块**——数据通过编排层（API/scripts）以函数参数传递
- `topology_steiner.py` 从 `topology_candidate.py` import `CandEdge` dataclass（唯一边界——纯数据类，零副作用）
- 每个模块独立可启用——用户跳过任意模块：若场景 JSON 已有对应字段 → 自动跳过

**对外依赖**：
- `config/`（Pydantic models + `ModelInput` dataclass）
- `physics/`（物理模型 API）
- `data/clustering.py`（k-medoids 复用——D34）
- osmnx + shapely（topology_candidate.py GIS 几何）
- HiGHS MILP（topology_steiner.py + siting_source.py）
- scipy.sparse.csgraph（siting_substation.py MST）

**依赖注入**（不直接 import optimization/）：
- `pipe_sizing.py` 和 `diagnostics.py` 通过 `solve_fn: Callable` 参数接收求解函数
- 编排层（API route 或 scripts/run_all.py）注入 `solve` 和 `build_investment_model`
- forge/ 零 optimization/ import——遵守 R11

**架构规则**：
- forge/ 不 import optimization/（R11）——通过函数注入接收 `solve`，迭代由编排层控制
- forge/ MILP 求解器：先仅 HiGHS MILP（perf 阶段可选 Gurobi/COPT）
- 用户可跳过 forge/ 直接手写 JSON——所有模块可选

## 2. topology_candidate.py + topology_steiner.py — 管网拓扑

### topology_candidate.py

```python
@dataclass
class CandEdge:
    from_zone: str
    to_zone: str
    length_m: float                # OSM 道路路径长度
    geometry: list[tuple[float, float]] | None  # 管段路径坐标


def generate_candidate_pipes(
    zone_centroids: dict[str, tuple[float, float]],   # zone_id → (lat, lon)
    existing_pipes: set[tuple[str, str]],              # 既有管段 zone 对
    road_graph: osmnx.MultiDiGraph | None = None,      # OSM 路网（默认自动下载）
) -> list[CandEdge]:
    """Delaunay 三角化 zone 质心 → GIS 过滤（剔除穿越水体/保护区）→ OSM 道路最短路径。

    候选集 = 所有 Delaunay+GIS 边中非既有的部分——允许加并行管段扩容。
    """
```

- 依赖 osmnx + shapely（forge/ 基础依赖）
- 弱完备性：Delaunay + 道路过滤在道路度量下 2-近似（推导 15）

### topology_steiner.py

```python
from .topology_candidate import CandEdge


def select_topology_steiner(
    candidate_edges: list[CandEdge],
    existing_pipes: set[tuple[str, str]],
    flow_estimates: dict[tuple[str, str], float],     # 流量估计初值 [MW]
    redundant_zones: dict[str, int] | None = None,     # zone_id → redundancy level
) -> list[CandEdge]:
    """Steiner MILP 从候选管段集中选择新增管段的最优子集。

    既有管段固定保留。|V| ≤ 36, |E_cand| ≤ 100——HiGHS MILP 可解（推导 13/19）。
    redundant_zones 中 zone 需 ≥ r_v 条边不相交通路终止于不同热源站。
    """
```

- 依赖 HiGHS MILP（forge/ 可选依赖——仅 Steiner MILP 场景需安装 HiGHS）
- 关键 zone 冗余约束（PLANNED §8.2.3）：双源 ≠ 双回路——两条通路终止于不同热源站

## 3. siting_*.py — 站址优化

### siting_source.py

```python
def select_heat_source_sites(
    zone_id: str,
    candidates: list[HeatSourceCandidate],   # 每候选站址：坐标 + 可安装技术 + 最大容量
    existing_sites: list[str],               # 既有站点 ID（排除）
    flow_estimates: dict[str, float],        # zone 级流量估计 [MW]
) -> list[SelectedSite]:
    """热源站选址 MILP——per-zone 独立，Z 个 MILP 全并发。
    每 zone ≤40 二元变量，~5 s 并发（推导 14）。
    """
```

- 依赖 HiGHS MILP
- 既有站点固定保留——仅对未指定站址的 zone 做选址

### siting_substation.py

```python
def suggest_substation_location(
    clusters: list[BuildingCluster],
    candidates: list[str],          # 候选建筑集群 ID；None → 全部可选
    distance_fn: Callable | None = None,  # 默认欧氏 × 1.3
) -> list[RootCandidate]:
    """MST 枚举全部候选根节点 → 按管长 + 热损年化成本排名 → top 3。
    影响量级 ~0.9%，不进入 LP 循环。
    """
```

- 依赖 scipy.sparse.csgraph（零求解器依赖）
- 距离函数可选 OSM 道路路径

### siting_storage.py

```python
def check_storage_feasibility(
    zone_id: str,
    storage_type: Literal["ptes", "btes", "ates"],
    gis_layers: dict[str, Any],     # 含水层/地质/土地覆盖图层
) -> StorageFeasibilityReport:
    """PTES/BTES/ATES 空间可行性 GIS 叠加。
    PTES 检查土地面积 + 坡度 + 洪水区；BTES 检查地质岩性；ATES 检查含水层参数。
    """
```

- 依赖 shapely（空间查询）
- 既有储热站排除——仅新增站点做 GIS 检查

## 4. clustering.py — 空间分区 + 密度

```python
from thermanexus.data.clustering import select_typical_days  # k-medoids 复用

@dataclass
class ZonePartitioningSuggestion:
    labels: np.ndarray              # 每建筑的 zone 标签
    outliers: np.ndarray            # 离群布尔掩码
    reachability_plot: np.ndarray   # 可达性距离（前端渲染）


def suggest_zone_partitioning(
    building_locations: np.ndarray,    # (n, 2)
    min_samples: int = 4,
    xi: float = 0.05,
    max_eps: float = 200.0,
) -> ZonePartitioningSuggestion:
    """OPTICS 自动建议 zone 分区。Marquant 2017。"""


def density_coefficient(
    building_locations: np.ndarray,
    zone_labels: np.ndarray,
) -> dict[int, float]:
    """每 zone 建筑密度系数——簇内平均建筑间距的归一化逆。高值 → 密集。Marquant 2017。"""
```

- `__init__.py` re-export `select_typical_days`：`from thermanexus.data.clustering import select_typical_days`
- 密度系数可来自聚类计算、GIS 建筑覆盖度数据、或用户手动指定——`classification.py` 只接受 `float`

## 5. classification.py — 规则引擎

```python
@dataclass
class ParadigmLabel:
    zone_id: str
    paradigm: Literal["centralized_loop", "microgrid", "standalone_hp"]
    heat_density_W_per_m2: float
    confidence: float               # 0–1，离阈值越远置信度越高


def classify_zone(
    zone_id: str,
    heat_density_W_per_m2: float,
    density_coeff: float | None = None,     # None → 仅用热密度 + 既有管网
    has_existing_pipes: bool = False,
) -> ParadigmLabel:
    """三输入分类。阈值：>50 → loop, 20–50 → microgrid, <20 → standalone_hp。
    密度系数 < 0.3 下调一档。既有管网 → 环网改造分类（D4 推导）。
    """


def classify_all_zones(
    zones: list[ZoneConfig],
    heat_densities: dict[str, float],
    density_coeffs: dict[str, float] | None = None,
    existing_pipes: set[str] | None = None,
) -> list[ParadigmLabel]:
```

- 零 ML/统计模型——纯阈值判定
- `density_coeff is None` → GIS 数据缺失时零退降

## 6. pipe_sizing.py — 离散管径枚举

```python
from collections.abc import Callable
from thermanexus.config import ModelInput, Config
from thermanexus.config.models import PipeDef


def enumerate_pipe_diameters(
    pipes: list[PipeDef],
    config: Config,
    input: ModelInput,
    solve_fn: Callable,                           # 注入：编排层传入 optimization.solver.solve
    build_investment_fn: Callable | None = None,  # 注入：编排层传入 build_investment_model
    diameter_options: list[float] | None = None,  # None → 中国标准 DN 表
) -> dict[tuple[str, str], float]:
    """逐管段枚举标准公称直径 → 跑投资 LP 比选 → 最小成本直径。

    1. 经济流速法 v=2.0 m/s → D₀
    2. 枚举 [D₀−2档, D₀+2档] ∩ (DN200, DN250, ..., DN1200)
    3. 对每种直径组合跑投资 LP → 比较总成本
    4. 返回 {(from, to): optimal_diameter_mm}

    solve_fn 和 build_investment_fn 由编排层注入——forge/ 不 import optimization/。
    """
```

- 编排层（API/scripts）注入 `solve` 和 `build_investment_model`——迭代进度可观测
- 最优性间隙 ≤4%（推导 D3 §3.4–3.6）

## 7. diagnostics.py — 诊断工具

```python
@dataclass
class HomogeneityReport:
    zone_hi: dict[str, float]
    recommendation: str | None

@dataclass
class AggregationAuditReport:
    n_typical_days: list[int]
    cost_deviation_pct: list[float]
    recommended_k: int

@dataclass
class LeidenReport:
    ari_vs_optics: float
    is_consistent: bool


def audit_homogeneity(
    demand: np.ndarray, zone_labels: list[str],
) -> HomogeneityReport:
    """Jafari-Marandi 2016：簇内两两负荷相关系数均值。HI < 0.7 → 建议重分区。"""

def audit_aggregation_error(
    config: Config,
    input: ModelInput,
    solve_fn: Callable,                           # 注入：编排层传入
    n_typical_days_list: list[int] = [6, 12, 18, 24],
) -> AggregationAuditReport:
    """不同 K → 跑投资 LP → 成本偏差曲线。solve_fn 由编排层注入。"""

def cross_validate_leiden(
    demand_corr: np.ndarray, spatial_adjacency: np.ndarray, optics_labels: np.ndarray,
) -> LeidenReport:
    """Leiden 社区检测交叉验证 OPTICS 分区。Traag et al. 2019。ARI > 0.8 → 一致。"""
```

- `audit_aggregation_error()` 通过注入的 `solve_fn` 调 LP——与 pipe_sizing 一致
- 三个函数独立——用户可选择性运行

## 8. TDD 测试策略

| 模块 | 测试数（预估） | 关键断言 |
|------|--------------|---------|
| `topology_candidate.py` | ~8 | Delaunay 边数 ≤ 3×|Z|、GIS 过滤后无穿水边 |
| `topology_steiner.py` | ~6 | 既有管段全部保留、Steiner 连通所有 zone、冗余 zone 度 ≥ r_v |
| `siting_source.py` | ~5 | 既有站点排除、Z 个 MILP 独立解、容量在候选上限内 |
| `siting_substation.py` | ~5 | 推荐根 = MST 最小边权和、top 3 排名单调 |
| `siting_storage.py` | ~4 | PTES 坡度 >15% → 不可行、ATES 无含水层 → 不可行 |
| `clustering.py` | ~8 | OPTICS 簇数 ≥ 1、密度系数 ∈ (0, 1] |
| `classification.py` | ~8 | 热密度 >50 → loop、密度 <0.3 下调、density_coeff=None → 不崩溃 |
| `pipe_sizing.py` | ~5 | 最优直径在候选集中、成本 ≤ 经济流速初值 |
| `diagnostics.py` | ~8 | HI ∈ [−1, 1]、聚合误差随 K 递减、ARI ∈ [−1, 1] |

**TDD 顺序**（对齐依赖拓扑——不含 forge/ 内部模块间 import）：
1. `topology_candidate.py`——零 forge 内部依赖
2. `siting_storage.py`——零 forge 内部依赖（可与 1 并行）
3. `clustering.py`——依赖 data/clustering.py（k-medoids 复用）
4. `classification.py`——依赖 config/ + 接受 float 参数（无需 forge 模块）
5. `siting_substation.py`——依赖 scipy（零 forge 内部依赖）
6. `topology_steiner.py`——依赖 topology_candidate.py（仅 CandEdge dataclass）
7. `siting_source.py`——依赖 HiGHS MILP
8. `pipe_sizing.py`——依赖 topology_candidate.py + optimization/（纯数据接口）
9. `diagnostics.py`——依赖聚类输出 + optimization/（纯数据接口）

**覆盖率目标**：≥85%。

## 9. 关键决策记录

| # | 决策 | 选择 | DECISIONS.md |
|---|------|------|-------------|
| 1 | forge/ ↔ optimization/ 接口 | 函数注入——pipe_sizing 和 diagnostics 通过 `solve_fn: Callable` 参数接收求解函数，不 import optimization/ | — |
| 2 | 模块间依赖 | 不 import 兄弟模块——数据通过编排层传递 | — |
| 3 | topology 文件拆分 | topology_candidate.py + topology_steiner.py | — |
| 4 | siting 文件拆分 | siting_source.py + siting_substation.py + siting_storage.py | — |
| 5 | Steiner MILP 求解器 | 先仅 HiGHS MILP，perf 阶段可选 Gurobi/COPT | — |
| 6 | k-medoids 复用 | `forge/clustering.py` 从 `data/clustering.py` import | D34 |
| 7 | 管径枚举迭代控制 | 编排层注入 solve_fn + 控制迭代循环——不嵌入 forge 内部 | — |
| 8 | 分类阈值 | D4 推导：50/20 W/m² + 密度系数下调 + 既有管网优先 | D4 |

## 10. 依赖的推导文档

| # | 推导 | 支撑的模块 |
|---|------|----------|
| 10 | GIS 候选管段生成 | `topology_candidate.py` |
| 13 | Steiner 树 MILP 道路度量 | `topology_steiner.py` |
| 14 | 热源站选址 MILP | `siting_source.py` |
| 15 | GIS 候选弱完备性 | `topology_candidate.py` |
| 16 | 水力-热力单调收敛 | `diagnostics.py`（收敛判据） |
| 18 | k-medoids Φ_K 上界 | `clustering.py`（k-medoids 复用） |
| 19 | Steiner MILP 正确性 | `topology_steiner.py` |
| D3 | 管径固定参数论证 | `pipe_sizing.py` |
| D4 | 分类阈值断点分析 | `classification.py` |
| X4 | OPTICS + HI + Leiden 协同 | `clustering.py`, `diagnostics.py` |
| 24 🔲 | 热力站 MST 最优性 | `siting_substation.py` |

---

*forge/ 设计规格 · 版本 1.0 · 2026-06-19*
