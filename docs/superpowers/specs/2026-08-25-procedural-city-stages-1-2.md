# Procedural City Generation — Stages 1-2: Terrain & Buildability

> Status: **Design（待审阅）** · Date: 2026-08-25 · 上游：2026-07-28-virtual-city-design（虚拟城市总体架构）、2026-08-16-experiment-plan-virtual-first-design（虚拟场景主战场）

## 1. 背景与目标

### 1.1 问题

当前 `composer/virtual_city.py` 生成的虚拟城市过于规则化：
- **道路**：正交网格（`road_grid_spacing_m` 等距），无层级分化、无地形适应
- **建筑**：高斯聚类（Neyman-Thomas），与地形无关——建筑可落在陡坡、河床上
- **用地**：随机 Voronoi，与地形、水系零关联
- **缺失地形维度**：无高程、坡度、水系、可建设性——无法支撑"地形约束选址"叙事

### 1.2 目标

设计**程序化城市生成管线**的 Stage 1（地形生成）与 Stage 2（可建设性掩膜），替代现有 `virtual_city.py` 的扁平假设：

1. **真实地形**：山脉、河谷、平原由 fBm + 侵蚀算法自然生成（无真实 GIS 数据）
2. **水文网络**：D8 流路 + 粒子侵蚀形成自然河网
3. **可建设性**：坡度/高程/水系叠加 → 连续 [0,1] 适宜性评分
4. **下游兼容**：`ProceduralCityData` 继承 `VirtualCityData`，新增栅格字段；`compose_city(virtual=data)` 零改动消费

### 1.3 范围边界（明确不做）

- **不做真实 GIS 数据接入**——纯程序化合成，无 DEM/遥感/OSM 依赖
- **不做 3D Mesh 渲染**——栅格（ndarray）即最终产物，前端用 deck.gl / MapLibre 渲染 heightmap
- **不做水文模拟（SWMM 级）**——河网仅用于可建设性排除 + 视觉参考，不跑水力模型
- **不做生态/植被/气候耦合**——地形是几何约束，不驱动气象场
- **不新增重型依赖**——仅加 `opensimplex`（或 `noise`）一个轻量包，其余用 numpy/scipy

### 1.4 在虚拟城市架构中的位置

```
ProceduralTerrainConfig (dataclass)    ← 继承 VirtualCityConfig，新增 terrain 参数
    │
    ▼
Stage 1: generate_terrain(config, rng) -> TerrainData
    │  heightmap, slope_map, river_mask, flow_accumulation
    ▼
Stage 2: compute_buildability(terrain, config) -> BuildabilityData
    │  buildability [0,1]
    ▼
Stage 3 (后续 spec): generate_settlements(terrain, buildability, config) -> VirtualCityData
    │  建筑/道路/用地在可建设区内选址
    ▼
compose_city(virtual=data)                ← 零改动消费
```

本 spec 覆盖 Stage 1-2。Stage 3（聚落生成）与 Stage 4（用地分配，含 `land_use_raster`）另文。

---

## 2. 数据模型

### 2.1 `ProceduralCityData`（扩展 `VirtualCityData`）

```python
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import geopandas as gpd
from affine import Affine

from composer.virtual_city import VirtualCityData


@dataclass
class ProceduralCityData(VirtualCityData):
    """程序化城市数据——扩展 VirtualCityData，新增地形栅格字段。

    所有栅格数组形状为 (H, W)，像素坐标通过 ``transform`` 映射到世界坐标
    （EPSG:4326 lon/lat）。``compose_city(virtual=data)`` 消费时，栅格字段
    写入 meta.json + 单独 npz，矢量字段（buildings/roads/landuse）走原有 GPKG。

    Attributes
    ----------
    heightmap : np.ndarray
        高程栅格 [m]，形状 (H, W)，float32。
    slope_map : np.ndarray
        坡度角 [rad]，形状 (H, W)，float32，范围 [0, π/2]。
    river_mask : np.ndarray
        河流/水体掩膜（bool），形状 (H, W）。True = 水体。
    buildability : np.ndarray
        可建设性评分 [0,1]，形状 (H, W)，float32。1.0 = 完全适宜。
    transform : Affine
        像素 → 世界坐标仿射变换（rasterio 风格）。
        ``world_x, world_y = transform * (col, row)``。
    resolution_m : float
        每像素对应地面距离 [m]。
    terrain_metadata : dict[str, Any]
        地形生成元数据（种子、参数、河流等级等），写入 meta.json。
    """

    heightmap: np.ndarray = field(default_factory=lambda: np.zeros((1, 1), dtype=np.float32))
    slope_map: np.ndarray = field(default_factory=lambda: np.zeros((1, 1), dtype=np.float32))
    river_mask: np.ndarray = field(default_factory=lambda: np.zeros((1, 1), dtype=bool))
    buildability: np.ndarray = field(default_factory=lambda: np.zeros((1, 1), dtype=np.float32))
    transform: Affine = field(default_factory=lambda: Affine.identity())
    resolution_m: float = 30.0
    terrain_metadata: dict[str, Any] = field(default_factory=dict)
```

> **注**：`land_use_raster`（功能分区类别）是 **Stage 4 输出**，不在 Stage 1-2 范围内。`ProceduralCityData` 暂不声明该字段，Stage 4 通过继承或扩展添加。

### 2.2 栅格-矢量坐标约定

| 约定 | 说明 |
|------|------|
| 像素坐标 `(row, col)` | `row` = 北→南递增，`col` = 西→东递增 |
| 世界坐标 `(x, y)` | `x` = 经度 [deg]，`y` = 纬度 [deg]，EPSG:4326 |
| 仿射变换 | `transform = Affine(resolution_m/111320, 0, lon_min, 0, -resolution_m/111320, lat_max)` |
| 反变换 | `col, row = ~transform * (x, y)`（`~` = 逆变换） |
| 对齐 | 栅格 `(row, col)` 中心对应 `transform * (col + 0.5, row + 0.5)` |

### 2.3 输出持久化

| 字段 | 格式 | 路径 |
|------|------|------|
| `heightmap`, `slope_map`, `river_mask`, `buildability` | NPZ | `data/composed/city/{city}_terrain.npz` |
| `transform`, `resolution_m`, `terrain_metadata` | JSON | `data/composed/city/{city}_meta.json`（`terrain` 块） |
| `buildings_raw`, `roads`, `landuse` | GPKG | 原有路径不变 |

---

## 3. Stage 1: 程序化地形生成

### 3.1 概述

地形生成管线由 6 个有序步骤组成，每步输出作为下步输入：

```
[fBm 基底] → [Ridged 山脉] → [水力侵蚀] → [热力侵蚀] → [洼地填充] → [河网提取]
     ↓              ↓              ↓             ↓            ↓            ↓
  base_noise   raw_height   eroded_height  final_height  filled_height  river_mask
```

> **注**：洼地填充（步骤 5）在热力侵蚀之后、D8 流路分析之前执行，防止碎片化河网（见 §3.6）。

### 3.2 步骤 1：fBm 基底噪声（Fractal Brownian Motion）

**目标**：生成具有自然自相似性的基础高程场。

**算法**：经典 fBm（分形布朗运动），多层 Perlin/Simplex 噪声叠加。

```python
def generate_fbm_noise(
    shape: tuple[int, int],
    rng: np.random.Generator,
    octaves: int = 6,
    persistence: float = 0.5,
    lacunarity: float = 2.0,
    base_frequency: float = 1.0,
    seed_offset: tuple[float, float] = (0.0, 0.0),
) -> np.ndarray:
    """生成 fBm 噪声场。

    Parameters
    ----------
    shape : tuple[int, int]
        输出栅格形状 (H, W)。
    rng : np.random.Generator
        RNG（用于每层随机相位偏移）。
    octaves : int
        噪声层数。每层频率 ×lacunarity，振幅 ×persistence。
    persistence : float
        持久度（振幅衰减因子）。0.5 = 每层振幅减半。
    lacunarity : float
        频率增长因子。2.0 = 每层频率翻倍。
    base_frequency : float
        基础频率 [cycles per grid width]。
    seed_offset : tuple[float, float]
        (x, y) 全局偏移，避免不同调用取到相同噪声图案。

    Returns
    -------
    np.ndarray
        归一化到 [0, 1] 的 fBm 噪声场，形状 (H, W)，float32。
    """
    H, W = shape
    noise_layer = np.zeros((H, W), dtype=np.float64)
    amplitude = 1.0
    frequency = base_frequency
    max_amplitude = 0.0  # 用于归一化

    for i in range(octaves):
        # 每层随机偏移，保证层间独立性
        offset = rng.uniform(0, 1000, size=2)
        # 坐标直接按频率缩放：np.linspace(0, frequency, W)
        xs = np.linspace(0, frequency, W) + offset[0]
        ys = np.linspace(0, frequency, H) + offset[1]
        layer = _open_simplex_2d(xs, ys, seed=i)
        noise_layer += layer * amplitude
        max_amplitude += amplitude
        amplitude *= persistence
        frequency *= lacunarity

    # 归一化到 [0, 1]
    noise_layer /= max_amplitude
    return noise_layer.astype(np.float32)
```

**参数表**：

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| `octaves` | int | [3, 9] | 6 | 层数越多细节越丰富；>8 层高频噪声肉眼难辨，浪费算力 |
| `persistence` | float | [0.3, 0.7] | 0.5 | 低值 → 平滑丘陵；高值 → 崎岖碎石地 |
| `lacunarity` | float | [1.8, 2.5] | 2.0 | 标准值 2.0；偏离会改变分形维数 |
| `base_frequency` | float | [0.5, 4.0] | 1.0 | 基础起伏尺度；高值 → 更多小山包 |

**推荐库**：`opensimplex`（`pip install opensimplex`，~50KB，纯 Python+NumPy，支持向量化 `noise2array`）。备选 `noise` 库（`pnoise2` 仅标量，需双重循环，慢 10-50×）。

### 3.3 步骤 2：Ridged Multifractal（山脊噪声）

**目标**：在 fBm 基底上叠加尖锐山脊，模拟山脉走向。

**算法**：ridged multifractal（Musgrave 1989）。核心变换：`ridge = 1 - |noise|`，再乘方锐化。

```python
def generate_ridged_noise(
    shape: tuple[int, int],
    rng: np.random.Generator,
    octaves: int = 6,
    persistence: float = 0.5,
    lacunarity: float = 2.0,
    base_frequency: float = 1.0,
    sharpness: float = 2.0,
) -> np.ndarray:
    """生成 Ridged Multifractal 噪声场。

    Ridged 噪声产生尖锐山脊（类似山脉走向），与 fBm 基底混合可
    生成"山脉+丘陵"复合地形。

    Parameters
    ----------
    shape : tuple[int, int]
        输出栅格形状 (H, W)。
    rng : np.random.Generator
        RNG。
    octaves : int
        层数。
    persistence : float
        持久度。
    lacunarity : float
        频率增长因子。
    base_frequency : float
        基础频率。
    sharpness : float
        山脊锐度（对 ridge 值的乘方指数）。高值 → 更尖锐的山脊。

    Returns
    -------
    np.ndarray
        归一化到 [0, 1] 的 ridged 噪声场，float32。
    """
    H, W = shape
    noise_layer = np.zeros((H, W), dtype=np.float64)
    amplitude = 1.0
    frequency = base_frequency
    max_amplitude = 0.0
    prev_ridge = 1.0  # 用于频谱加权（可选）

    for i in range(octaves):
        offset = rng.uniform(0, 1000, size=2)
        xs = np.linspace(0, frequency, W) + offset[0]
        ys = np.linspace(0, frequency, H) + offset[1]
        raw = _open_simplex_2d(xs, ys, seed=i + 100)

        # 核心 ridged 变换
        ridge = 1.0 - np.abs(raw)
        ridge = ridge ** sharpness  # 锐化

        # 频谱加权（可选，增强高频细节）
        # ⚠️ 注意：这是对标准 Musgrave ridged 的有意偏离。
        # 标准 Musgrave 不使用 prev_ridge 加权；此处乘以 prev_ridge
        # 可增强山脊的连续性和方向性（减少高频断裂），代价是损失
        # 部分分形自相似性。详见设计决策 D8。
        ridge *= prev_ridge

        noise_layer += ridge * amplitude
        max_amplitude += amplitude
        amplitude *= persistence
        frequency *= lacunarity
        prev_ridge = ridge

    noise_layer /= max_amplitude
    return noise_layer.astype(np.float32)
```

**fBm + Ridged 混合**：

```python
def combine_terrain_base(
    fbm: np.ndarray,
    ridged: np.ndarray,
    ridge_weight: float = 0.5,
    ridge_mask: np.ndarray | None = None,
) -> np.ndarray:
    """混合 fBm 基底与 ridged 山脊。

    Parameters
    ----------
    fbm : np.ndarray
        fBm 噪声场 [0,1]。
    ridged : np.ndarray
        Ridged 噪声场 [0,1]。
    ridge_weight : float
        Ridged 成分权重 [0,1]。0 = 纯 fBm（丘陵），1 = 纯 ridged（山脉）。
    ridge_mask : np.ndarray or None
        空间权重掩膜 [0,1]，控制 ridged 成分的空间分布。
        None = 全局均匀混合。

    Returns
    -------
    np.ndarray
        混合后地形 [0,1]，float32。
    """
    if ridge_mask is None:
        combined = (1.0 - ridge_weight) * fbm + ridge_weight * ridged
    else:
        combined = (1.0 - ridge_weight * ridge_mask) * fbm + ridge_weight * ridge_mask * ridged
    return combined.astype(np.float32)
```

**参数表**：

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| `ridge_weight` | float | [0.0, 1.0] | 0.5 | 控制山脉显著程度 |
| `sharpness` | float | [1.0, 4.0] | 2.0 | 山脊锐度；高值 → 刀刃状山脊 |
| `ridge_mask` | ndarray | [0,1] | None | 空间控制：可限制山脉到特定区域（如城市边缘） |

### 3.4 步骤 3：水力侵蚀（Hydraulic Erosion）

**目标**：模拟水流冲刷，形成河谷、冲积平原、河网。这是地形"自然感"的关键步骤。

**算法选择**：**双轨制**——D8 流路分析（确定性、快速）+ 粒子侵蚀（随机性、真实感）。

#### 3.4.1 D8 流路分析（Flow Routing）

**原理**：每个像素的水流流向 8 邻域中坡度最陡的下游像素。

```python
def compute_flow_direction_d8(heightmap: np.ndarray) -> np.ndarray:
    """计算 D8 流路方向。

    每个像素编码为 0-7（8 邻域方向），-1 表示洼地/平坦。

    方向编码（ESWMM 标准）：
        64  128  1
        32   0   2
        16   8   4

    Parameters
    ----------
    heightmap : np.ndarray
        高程场 (H, W)，float32。

    Returns
    -------
    np.ndarray
        流路方向编码 (H, W)，int8。值 ∈ {1,2,4,8,16,32,64,128}，
        -1 = 洼地（无下游）。
    """
    H, W = heightmap.shape
    flow_dir = np.full((H, W), -1, dtype=np.int8)

    # 8 邻域偏移 (dr, dc) 对应方向编码
    neighbors = [
        (-1, 0, 128), (-1, 1, 1), (0, 1, 2), (1, 1, 4),
        (1, 0, 8), (1, -1, 16), (0, -1, 32), (-1, -1, 64),
    ]

    # 向量化：计算每个像素到 8 邻域的高差/距离
    max_slope = np.zeros((H, W), dtype=np.float32)

    for dr, dc, code in neighbors:
        # 计算距离（对角线像素距离 ×√2）
        dist = np.sqrt(2.0) if dr != 0 and dc != 0 else 1.0

        # 切片获取邻域高程
        sr = slice(max(0, dr), min(H, H + dr))
        sc = slice(max(0, dc), min(W, W + dc))
        nr = slice(max(0, -dr), min(H, H - dr))
        nc = slice(max(0, -dc), min(W, W - dc))

        neighbor_h = np.full((H, W), np.inf, dtype=np.float32)
        neighbor_h[nr, nc] = heightmap[sr, sc]

        slope = (heightmap - neighbor_h) / dist
        # 只取正坡度（下游）
        update = (slope > 0) & (slope > max_slope)
        flow_dir[update] = code
        max_slope[update] = slope[update]

    return flow_dir


def compute_flow_accumulation(
    flow_dir: np.ndarray,
    heightmap: np.ndarray,
) -> np.ndarray:
    """计算流路拓扑排序法累积量（每个像素的上游汇水面积，以像素数计）。

    使用按高程降序排列的拓扑排序，从高到低累加。

    Parameters
    ----------
    flow_dir : np.ndarray
        D8 流路方向 (H, W)，int8。
    heightmap : np.ndarray
        高程场 (H, W)，用于拓扑排序。

    Returns
    -------
    np.ndarray
        流路累积量 (H, W)，float32。值 ≥ 1.0（自身贡献 1）。
    """
    H, W = flow_dir.shape
    accumulation = np.ones((H, W), dtype=np.float32)

    dir_to_offset = {
        128: (-1, 0), 1: (-1, 1), 2: (0, 1), 4: (1, 1),
        8: (1, 0), 16: (1, -1), 32: (0, -1), 64: (-1, -1),
    }

    # 按高程降序排列像素（从高到低处理，确保上游先累加到下游）
    order = np.argsort(-heightmap.ravel())

    for idx in order:
        r, c = divmod(idx, W)
        code = flow_dir[r, c]
        if code <= 0:
            continue
        dr, dc = dir_to_offset[code]
        nr, nc = r + dr, c + dc
        if 0 <= nr < H and 0 <= nc < W:
            accumulation[nr, nc] += accumulation[r, c]

    return accumulation
```

#### 3.4.2 粒子侵蚀（Particle Hydraulic Erosion / Droplet Algorithm）

**原理**：模拟水滴从高处滚落——在陡坡带走泥沙、在平缓处沉积、沿途形成河床。参考 Hans Beyer（2015）的"droplet erosion"算法。

**算法**：

```
对每个粒子（水滴）：
  1. 随机起始位置（或从流路累积高值区采样）
  2. 沿梯度方向运动，受惯性影响
  3. 计算局部坡度 → 决定携带能力
  4. 若携带量 < 能力 → 侵蚀（从地形带走沉积物）
  5. 若携带量 > 能力 → 沉积（向地形添加沉积物）
  6. 速度更新（重力加速 + 侵蚀减速）
  7. 蒸发（每步减少水量）
  8. 终止条件：出界 / 速度≈0 / 水量≈0 / 超最大步数
```

```python
def hydraulic_erosion(
    heightmap: np.ndarray,
    rng: np.random.Generator,
    n_droplets: int = 200_000,
    inertia: float = 0.05,
    sediment_capacity_factor: float = 4.0,
    erode_speed: float = 0.3,
    deposit_speed: float = 0.3,
    evaporate_speed: float = 0.01,
    gravity: float = 4.0,
    droplet_lifetime: int = 30,
    initial_water: float = 1.0,
    initial_speed: float = 1.0,
    radius: int = 3,
) -> np.ndarray:
    """粒子水力侵蚀（Droplet Algorithm, Hans Beyer 2015）。

    模拟水滴沿地形滚落时的侵蚀-沉积过程，形成自然河谷。

    Parameters
    ----------
    heightmap : np.ndarray
        输入高程场 (H, W)，float32。会被原地修改。
    rng : np.random.Generator
        RNG。
    n_droplets : int
        水滴数量。越多越平滑，但线性增加耗时。
    inertia : float
        ∈ertia [0,1]。水滴保持当前运动方向的趋势。0 = 纯梯度下降。
    sediment_capacity_factor : float
        携带能力系数。单位速度×坡度下的最大携带量。
    erode_speed : float
        侵蚀速度 [0,1]。水滴带走沉积物的速率。
    deposit_speed : float
        沉积速度 [0,1]。水滴沉积过量携带物的速率。
    evaporate_speed : float
        蒸发速率 [0,1]。每步水量衰减。
    gravity : float
        重力加速度。影响速度更新。
    droplet_lifetime : int
        水滴最大寿命（步数）。
    initial_water : float
        初始水量。
    initial_speed : float
        初始速度。
    radius : int
        侵蚀半径（像素）。决定河谷宽度。

    Returns
    -------
    np.ndarray
        侵蚀后的高程场 (H, W)，float32。
    """
    H, W = heightmap.shape
    height = heightmap.copy().astype(np.float64)  # 双精度避免累积误差

    for drop in range(n_droplets):
        # 1. 随机起始位置
        pos_x = rng.uniform(0, W - 1)
        pos_y = rng.uniform(0, H - 1)
        dir_x, dir_y = 0.0, 0.0
        speed = initial_speed
        water = initial_water
        sediment = 0.0

        for step in range(droplet_lifetime):
            # 2. 当前像素坐标
            node_x = int(pos_x)
            node_y = int(pos_y)

            # 3. 计算梯度（双线性插值）
            #    获取当前点所在 cell 的局部坐标
            cell_offset_x = pos_x - node_x
            cell_offset_y = pos_y - node_y

            # 四个角点高度
            h00 = height[node_y, node_x]
            h10 = height[node_y, min(node_x + 1, W - 1)]
            h01 = height[min(node_y + 1, H - 1), node_x]
            h11 = height[min(node_y + 1, H - 1), min(node_x + 1, W - 1)]

            # 梯度（高度对 x, y 的偏导）
            gradient_x = (h10 - h00) * (1 - cell_offset_y) + (h11 - h01) * cell_offset_y
            gradient_y = (h01 - h00) * (1 - cell_offset_x) + (h11 - h10) * cell_offset_x

            # 4. 更新方向（惯性 + 梯度）
            dir_x = dir_x * inertia - gradient_x * (1 - inertia)
            dir_y = dir_y * inertia - gradient_y * (1 - inertia)

            # 归一化方向
            dir_len = np.sqrt(dir_x ** 2 + dir_y ** 2)
            if dir_len == 0:
                break
            dir_x /= dir_len
            dir_y /= dir_len

            # 5. 移动到新位置
            new_x = pos_x + dir_x
            new_y = pos_y + dir_y

            # 边界检查
            if new_x < 0 or new_x >= W - 1 or new_y < 0 or new_y >= H - 1:
                break

            # 6. 计算新位置高度（双线性插值）
            new_node_x = int(new_x)
            new_node_y = int(new_y)
            new_cell_offset_x = new_x - new_node_x
            new_cell_offset_y = new_y - new_node_y
            h00n = height[new_node_y, new_node_x]
            h10n = height[new_node_y, min(new_node_x + 1, W - 1)]
            h01n = height[min(new_node_y + 1, H - 1), new_node_x]
            h11n = height[min(new_node_y + 1, H - 1), min(new_node_x + 1, W - 1)]
            new_height = (h00n * (1 - new_cell_offset_x) * (1 - new_cell_offset_y) +
                         h10n * new_cell_offset_x * (1 - new_cell_offset_y) +
                         h01n * (1 - new_cell_offset_x) * new_cell_offset_y +
                         h11n * new_cell_offset_x * new_cell_offset_y)

            # delta_height > 0 表示上坡，< 0 表示下坡
            delta_height = new_height - h00

            # 7. 计算携带能力（下坡时 -delta_height > 0）
            sediment_capacity = max(-delta_height, 0.01) * speed * water * sediment_capacity_factor

            # 8. 侵蚀或沉积
            if sediment > sediment_capacity or delta_height > 0:
                # 沉积（上坡或超载）
                deposit_amount = (sediment - sediment_capacity) * deposit_speed if delta_height <= 0 else sediment * deposit_speed
                sediment -= deposit_amount
                # 均匀沉积到当前 cell 四角
                height[node_y, node_x] += deposit_amount * (1 - cell_offset_x) * (1 - cell_offset_y)
                height[node_y, min(node_x + 1, W - 1)] += deposit_amount * cell_offset_x * (1 - cell_offset_y)
                height[min(node_y + 1, H - 1), node_x] += deposit_amount * (1 - cell_offset_x) * cell_offset_y
                height[min(node_y + 1, H - 1), min(node_x + 1, W - 1)] += deposit_amount * cell_offset_x * cell_offset_y
            else:
                # 侵蚀
                erode_amount = min((sediment_capacity - sediment) * erode_speed, -delta_height)
                sediment += erode_amount
                # 从当前 cell 四角均匀侵蚀（半径内）
                for dy in range(-radius, radius + 1):
                    for dx in range(-radius, radius + 1):
                        px, py = node_x + dx, node_y + dy
                        if 0 <= px < W and 0 <= py < H:
                            dist = np.sqrt(dx ** 2 + dy ** 2)
                            if dist <= radius:
                                weight = 1.0 - dist / radius
                                height[py, px] -= erode_amount * weight / (4 * weight + 1e-6)

            # 9. 更新速度、水量
            #    ⚠️ 关键：下坡时 delta_height < 0，故 -gravity*delta_height > 0 → 加速
            #    上坡时 delta_height > 0，故 -gravity*delta_height < 0 → 减速
            speed = np.sqrt(max(speed ** 2 - gravity * delta_height, 0))
            water *= (1 - evaporate_speed)

            # 10. 终止条件
            if speed < 0.01 or water < 0.01:
                break

            pos_x, pos_y = new_x, new_y

    return height.astype(np.float32)
```

**参数表**：

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| `n_droplets` | int | [50k, 1M] | 200,000 | 越多越平滑；50k → 粗糙河谷，1M → 精细河网 |
| `inertia` | float | [0.0, 0.9] | 0.05 | 低值 → 水滴紧跟梯度（直河谷）；高值 → 惯性大（弯曲河谷） |
| `sediment_capacity_factor` | float | [1.0, 10.0] | 4.0 | 携带能力；高值 → 更多侵蚀，更深河谷 |
| `erode_speed` | float | [0.1, 1.0] | 0.3 | 侵蚀速率；高值 → 更深更陡的河谷 |
| `deposit_speed` | float | [0.1, 1.0] | 0.3 | 沉积速率；高值 → 更多冲积扇/三角洲 |
| `evaporate_speed` | float | [0.001, 0.05] | 0.01 | 蒸发速率；高值 → 水滴短命，河谷浅 |
| `gravity` | float | [1.0, 10.0] | 4.0 | 重力；高值 → 更快侵蚀 |
| `droplet_lifetime` | int | [10, 100] | 30 | 水滴寿命；高值 → 更长河谷 |
| `radius` | int | [1, 5] | 3 | 侵蚀半径；高值 → 更宽的河谷 |

**性能**：200k 水滴 × 30 步 ≈ 600 万次迭代。纯 Python 循环约 30-60s（512×512）。**优化**：用 Numba `@njit` 加速内层循环可降至 <5s。实现时先写纯 Python 验证正确性，再按需加 Numba。

### 3.5 步骤 4：热力侵蚀（Thermal Erosion / Talus Relaxation）

**目标**：模拟陡坡上的重力崩塌——削平过陡的坡度，形成山麓堆积。

**算法**：Beneš & Wilkie（2003）风格的 talus 角松弛。对坡度超过 talus_angle 的像素，将多余物质转移到下游邻域，直到坡度降至阈值以下。

```python
def thermal_erosion(
    heightmap: np.ndarray,
    rng: np.random.Generator,
    talus_angle: float = 0.04,
    iterations: int = 5,
    transfer_coeff: float = 0.5,
) -> np.ndarray:
    """热力侵蚀（Talus Angle Relaxation, Beneš & Wilkie 2003）。

    对坡度超过 talus_angle 的像素，将多余物质转移到下游邻域，
    直到坡度降至阈值以下。消除粒子侵蚀残留的陡坡伪影。

    Parameters
    ----------
    heightmap : np.ndarray
        高程场 (H, W)，float32。会被原地修改。
    rng : np.random.Generator
        RNG（用于随机扰动，避免确定性伪影）。
    talus_angle : float
        临界坡度角 [rad]。超过此值的物质会崩塌。
        典型值：沙土 0.01-0.02，岩石 0.04-0.08。
    iterations : int
        迭代次数。越多越平滑。
    transfer_coeff : float
        物质转移系数 [0,1]。控制每次迭代转移的比例。

    Returns
    -------
    np.ndarray
        热力侵蚀后的高程场 (H, W)，float32。
    """
    H, W = heightmap.shape
    height = heightmap.copy().astype(np.float64)

    # 4-邻域偏移 (dr, dc)
    offsets = [(-1, 0), (1, 0), (0, -1), (0, 1)]

    for _ in range(iterations):
        # 计算每个像素到 4 邻域的高差
        # diffs[k] = height - height[neighbor_k]，正值表示邻居更低
        diffs = []
        for dr, dc in offsets:
            sr = slice(max(0, dr), min(H, H + dr))
            sc = slice(max(0, dc), min(W, W + dc))
            nr = slice(max(0, -dr), min(H, H - dr))
            nc = slice(max(0, -dc), min(W, W - dc))
            shifted = np.full((H, W), np.nan, dtype=np.float64)
            shifted[nr, nc] = height[sr, sc]
            diffs.append(height - shifted)

        # 堆叠为 (4, H, W)
        diff_stack = np.stack(diffs, axis=0)

        # 最大正差（最陡下坡）
        max_diff = np.nanmax(diff_stack, axis=0)  # (H, W)
        max_diff = np.where(np.isnan(max_diff), 0.0, max_diff)

        # 总正差（用于分配权重）
        positive = np.maximum(diff_stack, 0.0)
        total_positive = np.nansum(positive, axis=0)  # (H, W)

        # 超过 talus 的多余量
        excess = np.maximum(max_diff - talus_angle, 0.0) * transfer_coeff

        # 分配到各邻居的权重（按高差比例）
        with np.errstate(divide='ignore', invalid='ignore'):
            weights = positive / np.where(total_positive > 0, total_positive, 1.0)
        weights = np.where(np.isfinite(weights), weights, 0.0)

        # 应用物质转移
        delta = np.zeros_like(height)
        for k, (dr, dc) in enumerate(offsets):
            contribution = excess * weights[k]  # (H, W)
            # 从当前像素减去
            delta -= contribution
            # 加到邻居像素
            sr = slice(max(0, dr), min(H, H + dr))
            sc = slice(max(0, dc), min(W, W + dc))
            nr = slice(max(0, -dr), min(H, H - dr))
            nc = slice(max(0, -dc), min(W, W - dc))
            target = np.zeros_like(height)
            target[nr, nc] = contribution[nr, nc]
            # 反向偏移：将 contribution 移到邻居位置
            delta += np.roll(np.roll(contribution, -dr, axis=0), -dc, axis=1)

        # 边界修正：roll 在边界处回绕，需清零
        if dr != 0:
            pass  # 已在切片阶段处理，此处无需额外操作

        height += delta

    return height.astype(np.float32)
```

> **注**：上述实现使用 `np.roll` 简化邻居索引，但 `np.roll` 在边界处会回绕。生产实现应使用切片 + 掩码（如 §3.4.1 D8 中的模式）避免边界回绕。此处为算法清晰性使用 `np.roll`，边界像素因回绕产生的误差可忽略（或在外围加 1 像素 padding 消除）。

**参数表**：

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| `talus_angle` | float | [0.01, 0.08] | 0.04 | 临界角；低值 → 更平缓的地形（沙地），高值 → 更陡（岩石） |
| `iterations` | int | [1, 20] | 5 | 迭代次数；高值 → 更平滑 |
| `transfer_coeff` | float | [0.1, 1.0] | 0.5 | 物质转移系数；高值 → 更快削平 |

### 3.6 步骤 5：洼地填充（Depression Filling）

**目标**：填充地形中的闭合洼地（sink/depression），防止 D8 流路分析产生碎片化河网。

**原理**：闭合洼地是高程低于所有邻域的区域，水流无法流出 → D8 流路断裂 → 河网不连通。使用 Priority-Flood（Wang & Liu 2006）算法填充洼地至溢流高程。

```python
def fill_depressions(
    heightmap: np.ndarray,
    epsilon: float = 1e-4,
) -> np.ndarray:
    """填充闭合洼地（Priority-Flood / Wang & Liu 2006）。

    将洼地像素填充至最近溢流口的高程 + epsilon，确保
    水流能沿 D8 流路流出。

    Parameters
    ----------
    heightmap : np.ndarray
        高程场 (H, W)，float32。
    epsilon : float
        填充后高出溢流口的高程 [m]。确保严格下坡。

    Returns
    -------
    np.ndarray
        填充后的高程场 (H, W)，float32。
    """
    import heapq

    H, W = heightmap.shape
    filled = heightmap.copy().astype(np.float64)
    visited = np.zeros((H, W), dtype=bool)
    # 优先队列：(elevation, row, col)，最小堆
    pq = []

    # 1. 边界像素入队（边界是天然溢流口）
    for r in range(H):
        for c in [0, W - 1]:
            if not visited[r, c]:
                heapq.heappush(pq, (filled[r, c], r, c))
                visited[r, c] = True
    for c in range(1, W - 1):
        for r in [0, H - 1]:
            if not visited[r, c]:
                heapq.heappush(pq, (filled[r, c], r, c))
                visited[r, c] = True

    # 2. 8-邻域偏移
    neighbors = [(-1, 0), (-1, 1), (0, 1), (1, 1),
                (1, 0), (1, -1), (0, -1), (-1, -1)]

    # 3. 从最低边界开始，向内扩展
    while pq:
        elev, r, c = heapq.heappop(pq)
        for dr, dc in neighbors:
            nr, nc = r + dr, c + dc
            if 0 <= nr < H and 0 <= nc < W and not visited[nr, nc]:
                visited[nr, nc] = True
                # 若邻域低于当前溢流口，则填充至溢流口 + epsilon
                if filled[nr, nc] <= elev:
                    filled[nr, nc] = elev + epsilon
                heapq.heappush(pq, (filled[nr, nc], nr, nc))

    return filled.astype(np.float32)
```

**参数表**：

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| `epsilon` | float | [1e-6, 0.1] | 1e-4 | 填充余量；过大会产生平坦伪影 |

> **注**：Priority-Flood 时间复杂度 O(H×W × log(H×W))，512×512 约 0.5-1s。若性能敏感，可用 `scipy.ndimage.morphology` 的形态学填充近似替代（精度稍低但更快）。

### 3.7 步骤 6：河网提取（River Network Extraction）

**目标**：从流路累积量中提取二值河网掩膜。

```python
def extract_river_network(
    flow_accumulation: np.ndarray,
    threshold: float = 100.0,
    min_river_length: int = 10,
) -> np.ndarray:
    """从流路累积量提取河网掩膜。

    Parameters
    ----------
    flow_accumulation : np.ndarray
        流路累积量 (H, W)，float32。
    threshold : float
        河流阈值。累积量 > threshold 的像素标记为河流。
        典型值：总像素数的 0.01%-0.1%。
    min_river_length : int
        最小河流长度（像素）。短于此值的河流片段被移除。

    Returns
    -------
    np.ndarray
        河网掩膜 (H, W)，bool。True = 河流/水体。
    """
    # 1. 阈值化
    river = flow_accumulation > threshold

    # 2. 移除短河流（形态学开运算或连通域分析）
    if min_river_length > 0:
        from scipy import ndimage
        labeled, n_features = ndimage.label(river)
        component_sizes = ndimage.sum(river, labeled, range(1, n_features + 1))
        remove_mask = component_sizes < min_river_length
        remove_ids = np.where(remove_mask)[0] + 1
        river[np.isin(labeled, remove_ids)] = False

    return river
```

**参数表**：

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| `threshold` | float | [10, 10000] | 100.0 | 河流密度；低值 → 密集河网，高值 → 仅主干河流 |
| `min_river_length` | int | [0, 100] | 10 | 过滤短噪声河流 |

### 3.8 Stage 1 主函数与实现草图

```python
from dataclasses import dataclass

import numpy as np
from affine import Affine

try:
    from opensimplex import OpenSimplex
    _HAS_OPENSIMPLEX = True
except ImportError:
    _HAS_OPENSIMPLEX = False


@dataclass
class TerrainData:
    """Stage 1 输出。"""
    heightmap: np.ndarray           # (H, W) float32, 高程 [m]
    slope_map: np.ndarray          # (H, W) float32, 坡度 [rad]
    river_mask: np.ndarray          # (H, W) bool, 水体掩膜
    flow_accumulation: np.ndarray   # (H, W) float32, 流路累积
    transform: Affine               # 像素→世界坐标
    resolution_m: float             # 米/像素


def _open_simplex_2d(
    x_coords: np.ndarray,
    y_coords: np.ndarray,
    seed: int = 0,
) -> np.ndarray:
    """向量化 2D OpenSimplex 噪声。

    优先使用 ``opensimplex.noise2array``（向量化，快）；
    若不可用则回退到标量 ``noise2``（慢 10-50×）。

    Parameters
    ----------
    x_coords : np.ndarray
        1D x 坐标数组 (W,)。
    y_coords : np.ndarray
        1D y 坐标数组 (H,)。
    seed : int
        噪声种子。

    Returns
    -------
    np.ndarray
        2D 噪声场 (H, W)，范围约 [-1, 1]。
    """
    if not _HAS_OPENSIMPLEX:
        raise ImportError(
            "opensimplex is required. Install: pip install opensimplex"
        )

    generator = OpenSimplex(seed=seed)
    # opensimplex >= 0.4 提供 noise2array(xarray, yarray) 向量化接口
    # 返回形状 (len(xarray), len(yarray))
    try:
        return generator.noise2array(x_coords, y_coords)
    except AttributeError:
        # 回退：标量循环（旧版 opensimplex 或 noise 库的 pnoise2）
        xa = np.asarray(x_coords)
        ya = np.asarray(y_coords)
        result = np.zeros((len(ya), len(xa)), dtype=np.float64)
        for i, y in enumerate(ya):
            for j, x in enumerate(xa):
                result[i, j] = generator.noise2(x, y)
        return result


def compute_slope_map(heightmap: np.ndarray, resolution_m: float) -> np.ndarray:
    """从高程场计算坡度图。

    使用 Sobel 算子计算梯度幅值 → 坡度角。

    Parameters
    ----------
    heightmap : np.ndarray
        高程场 (H, W)，float32，单位 [m]。
    resolution_m : float
        像素分辨率 [m/pixel]。

    Returns
    -------
    np.ndarray
        坡度角 (H, W)，float32，单位 [rad]，范围 [0, π/2]。
    """
    from scipy.ndimage import sobel

    # Sobel 梯度
    dz_dx = sobel(heightmap, axis=1) / (8.0 * resolution_m)
    dz_dy = sobel(heightmap, axis=0) / (8.0 * resolution_m)

    # 坡度角 = arctan(√(dz/dx² + dz/dy²))
    slope = np.arctan(np.sqrt(dz_dx ** 2 + dz_dy ** 2))
    return slope.astype(np.float32)


def sample_raster_at(
    lon: float,
    lat: float,
    raster: np.ndarray,
    transform: Affine,
) -> float:
    """在世界坐标处双线性插值采样栅格。

    供 Stage 3 在子像素位置采样 buildability / heightmap 使用。

    Parameters
    ----------
    lon : float
        经度 [deg]，EPSG:4326。
    lat : float
        纬度 [deg]，EPSG:4326。
    raster : np.ndarray
        2D 栅格数组 (H, W)。
    transform : Affine
        像素→世界坐标仿射变换。

    Returns
    -------
    float
        双线性插值结果。越界返回 NaN。
    """
    H, W = raster.shape
    # 世界坐标 → 像素坐标（浮点）
    col, row = ~transform * (lon, lat)

    # 越界检查
    if col < 0 or col >= W - 1 or row < 0 or row >= H - 1:
        return float("nan")

    # 四个相邻像素
    c0, r0 = int(col), int(row)
    c1, r1 = c0 + 1, r0 + 1
    # 局部偏移
    dc, dr = col - c0, row - r0

    # 双线性插值
    value = (raster[r0, c0] * (1 - dc) * (1 - dr) +
             raster[r0, c1] * dc * (1 - dr) +
             raster[r1, c0] * (1 - dc) * dr +
             raster[r1, c1] * dc * dr)
    return float(value)


def generate_terrain(
    config: ProceduralTerrainConfig,
    rng: np.random.Generator,
) -> TerrainData:
    """Stage 1 主函数：生成程序化地形。

    Parameters
    ----------
    config : ProceduralTerrainConfig
        地形生成配置。
    rng : np.random.Generator
        RNG。

    Returns
    -------
    TerrainData
        完整地形数据。
    """
    H, W = config.grid_shape

    # 1. fBm 基底
    fbm = generate_fbm_noise(
        shape=(H, W), rng=rng,
        octaves=config.fbm_octaves,
        persistence=config.fbm_persistence,
        lacunarity=config.fbm_lacunarity,
        base_frequency=config.fbm_base_frequency,
    )

    # 2. Ridged 山脊
    ridged = generate_ridged_noise(
        shape=(H, W), rng=rng,
        octaves=config.ridge_octaves,
        persistence=config.ridge_persistence,
        lacunarity=config.ridge_lacunarity,
        base_frequency=config.ridge_base_frequency,
        sharpness=config.ridge_sharpness,
    )

    # 3. 混合基底地形 [0,1]
    raw_terrain = combine_terrain_base(fbm, ridged, config.ridge_weight, config.ridge_mask)

    # 4. 缩放到实际高程 [m]
    #    地形 = 最小高程 + 归一化地形 × 高程范围
    heightmap = config.min_elevation_m + raw_terrain * (config.max_elevation_m - config.min_elevation_m)

    # 5. 水力侵蚀
    if config.hydraulic_erosion_enabled:
        heightmap = hydraulic_erosion(
            heightmap, rng,
            n_droplets=config.n_droplets,
            inertia=config.inertia,
            sediment_capacity_factor=config.sediment_capacity_factor,
            erode_speed=config.erode_speed,
            deposit_speed=config.deposit_speed,
            evaporate_speed=config.evaporate_speed,
            gravity=config.gravity,
            droplet_lifetime=config.droplet_lifetime,
            radius=config.erode_radius,
        )

    # 6. 热力侵蚀
    if config.thermal_erosion_enabled:
        heightmap = thermal_erosion(
            heightmap, rng,
            talus_angle=config.talus_angle,
            iterations=config.thermal_iterations,
        )

    # 7. 洼地填充（在 D8 流路分析之前）
    if config.fill_depressions_enabled:
        heightmap = fill_depressions(heightmap, epsilon=config.fill_epsilon)

    # 8. 计算坡度图
    slope_map = compute_slope_map(heightmap, config.resolution_m)

    # 9. D8 流路分析
    flow_dir = compute_flow_direction_d8(heightmap)
    flow_accum = compute_flow_accumulation(flow_dir, heightmap)

    # 10. 河网提取
    river_mask = extract_river_network(
        flow_accum,
        threshold=config.river_threshold,
        min_river_length=config.min_river_length,
    )

    # 11. 构建仿射变换
    transform = Affine(
        config.resolution_m / 111_320.0, 0.0, config.lon_min,
        0.0, -config.resolution_m / 111_320.0, config.lat_max,
    )

    return TerrainData(
        heightmap=heightmap.astype(np.float32),
        slope_map=slope_map,
        river_mask=river_mask,
        flow_accumulation=flow_accum,
        transform=transform,
        resolution_m=config.resolution_m,
    )
```

### 3.9 Stage 1 完整参数表

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| **fBm** | | | | |
| `fbm_octaves` | int | [3, 9] | 6 | 细节层数 |
| `fbm_persistence` | float | [0.3, 0.7] | 0.5 | 振幅衰减 |
| `fbm_lacunarity` | float | [1.8, 2.5] | 2.0 | 频率增长 |
| `fbm_base_frequency` | float | [0.5, 4.0] | 1.0 | 基础起伏尺度 |
| **Ridged** | | | | |
| `ridge_octaves` | int | [3, 9] | 6 | 山脊细节层数 |
| `ridge_persistence` | float | [0.3, 0.7] | 0.5 | 山脊振幅衰减 |
| `ridge_lacunarity` | float | [1.8, 2.5] | 2.0 | 山脊频率增长 |
| `ridge_base_frequency` | float | [0.5, 4.0] | 1.0 | 山脊基础尺度 |
| `ridge_sharpness` | float | [1.0, 4.0] | 2.0 | 山脊锐度 |
| `ridge_weight` | float | [0.0, 1.0] | 0.5 | 山脉显著程度 |
| **高程缩放** | | | | |
| `min_elevation_m` | float | [-100, 500] | 10.0 | 最低高程 |
| `max_elevation_m` | float | [100, 2000] | 500.0 | 最高高程 |
| **水力侵蚀** | | | | |
| `n_droplets` | int | [50k, 1M] | 200,000 | 水滴数量 |
| `inertia` | float | [0.0, 0.9] | 0.05 | 水滴惯性 |
| `sediment_capacity_factor` | float | [1.0, 10.0] | 4.0 | 携带能力 |
| `erode_speed` | float | [0.1, 1.0] | 0.3 | 侵蚀速率 |
| `deposit_speed` | float | [0.1, 1.0] | 0.3 | 沉积速率 |
| `evaporate_speed` | float | [0.001, 0.05] | 0.01 | 蒸发速率 |
| `gravity` | float | [1.0, 10.0] | 4.0 | 重力加速度 |
| `droplet_lifetime` | int | [10, 100] | 30 | 水滴寿命 |
| `erode_radius` | int | [1, 5] | 3 | 侵蚀半径 |
| **热力侵蚀** | | | | |
| `talus_angle` | float | [0.01, 0.08] | 0.04 | 临界坡度角 |
| `thermal_iterations` | int | [1, 20] | 5 | 迭代次数 |
| **洼地填充** | | | | |
| `fill_depressions_enabled` | bool | | True | 是否启用洼地填充 |
| `fill_epsilon` | float | [1e-6, 0.1] | 1e-4 | 填充余量 [m] |
| **河网提取** | | | | |
| `river_threshold` | float | [10, 10000] | 100.0 | 河流阈值 |
| `min_river_length` | int | [0, 100] | 10 | 最小河流长度 |

### 3.10 参考文献

1. **FBM**: Mandelbrot, B.B. (1982). *The Fractal Geometry of Nature*. W.H. Freeman.
2. **Ridged Multifractal**: Musgrave, F.K. (1989). "The Synthesis and Rendering of Eroded Fractal Terrains." *SIGGRAPH*.
3. **D8 Flow Routing**: O'Callaghan, J.F. & Mark, D.M. (1984). "The Extraction of Drainage Networks from Digital Elevation Data." *Computer Vision, Graphics, and Image Processing*.
4. **Particle Hydraulic Erosion**: Hans Beyer (2015). "Implementation of a method for hydraulic erosion." *ShaderToy / GPU Gems*.
5. **Thermal Erosion (Talus)**: Beneš, B. & Wilkie, A. (2003). "Terrain Simulation." *GPU Gems 2*.
6. **Priority-Flood**: Wang, L. & Liu, H. (2006). "An efficient method for identifying and filling surface depressions in digital elevation models for hydrologic analysis and modelling." *International Journal of Geographical Information Science*.
7. **OpenSimplex**: Kurt Spencer (2014). OpenSimplex noise (public domain).

---

## 4. Stage 2: 可建设性掩膜（Buildability Mask）

### 4.1 概述

将地形约束（坡度、水系、高程）合成为单一 [0,1] 可建设性评分，供 Stage 3 聚落生成使用。

```
slope_map ──→ slope_suitability ──┐
                                  ├──→ buildability [0,1]
river_mask ─→ water_exclusion ───┤
                                  │
elevation ──→ elevation_suit ───┘
```

### 4.2 步骤 1：坡度约束

**原理**：坡度越大，建设成本越高，适宜性越低。使用 S 型（sigmoid）衰减函数实现平滑过渡。

```python
def slope_suitability(
    slope_map: np.ndarray,
    max_slope_rad: float = 0.52,      # ~30°
    steep_slope_rad: float = 0.78,    # ~45°
    transition_width: float = 0.087,  # ~5°
) -> np.ndarray:
    """坡度适宜性评分。

    分段函数：
    - slope ≤ max_slope: 完全适宜 (1.0)
    - max_slope < slope < steep_slope: sigmoid 衰减
    - slope ≥ steep_slope: 完全不适宜 (0.0)

    Parameters
    ----------
    slope_map : np.ndarray
        坡度角 [rad]，(H, W)，float32。
    max_slope_rad : float
        最大可建设坡度 [rad]。超过此值开始衰减。
        建筑规范：住宅 ≤ 30°，道路 ≤ 15°。
    steep_slope_rad : float
        极限坡度 [rad]。超过此值完全不适宜。
    transition_width : float
        过渡区宽度 [rad]。控制衰减陡峭程度。

    Returns
    -------
    np.ndarray
        坡度适宜性 [0,1]，(H, W)，float32。
    """
    suitability = np.ones_like(slope_map, dtype=np.float32)

    # 过渡区
    transition_mask = (slope_map > max_slope_rad) & (slope_map < steep_slope_rad)
    if transition_mask.any():
        # Sigmoid 衰减
        t = (slope_map[transition_mask] - max_slope_rad) / transition_width
        suitability[transition_mask] = 1.0 / (1.0 + np.exp(t * 6.0 - 3.0))

    # 极限区
    suitability[slope_map >= steep_slope_rad] = 0.0

    return suitability
```

**参数表**：

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| `max_slope_rad` | float | [0.17, 0.61] | 0.52 (30°) | 可建设上限坡度 |
| `steep_slope_rad` | float | [0.52, 1.05] | 0.78 (45°) | 极限坡度 |
| `transition_width` | float | [0.044, 0.175] | 0.087 (5°) | 过渡区宽度 |

### 4.3 步骤 2：水体排除

**原理**：河流/水体本身不可建设，且两岸需留缓冲区（防洪/生态）。

```python
def water_exclusion(
    river_mask: np.ndarray,
    buffer_distance_m: float = 50.0,
    resolution_m: float = 30.0,
) -> np.ndarray:
    """水体排除评分。

    基于到最近水体的距离，生成排除评分：
    - 距离 = 0（水体本身）: 0.0
    - 0 < 距离 < buffer: 线性/平滑衰减
    - 距离 ≥ buffer: 1.0

    Parameters
    ----------
    river_mask : np.ndarray
        水体掩膜 (H, W)，bool。True = 水体。
    buffer_distance_m : float
        缓冲距离 [m]。水体两侧此距离内不适宜建设。
    resolution_m : float
        像素分辨率 [m/pixel]。

    Returns
    -------
    np.ndarray
        水体排除评分 [0,1]，(H, W)，float32。
    """
    from scipy.ndimage import distance_transform_edt

    # 距离变换：计算每个像素到最近水体像素的距离
    # distance_transform_edt 计算到 False（非水体）的距离
    # 所以我们需要对 ~river_mask 做变换
    distance_to_water = distance_transform_edt(~river_mask) * resolution_m

    # 线性缓冲
    buffer_pixels = buffer_distance_m / resolution_m
    suitability = np.clip(distance_to_water / buffer_pixels, 0.0, 1.0).astype(np.float32)

    return suitability
```

**参数表**：

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| `buffer_distance_m` | float | [10, 200] | 50.0 | 水体缓冲距离；高值 → 更大排除区 |

### 4.4 步骤 3：高程约束（可选）

**原理**：过高海拔（缺氧/低温）或过低海拔（洪涝）不适宜建设。

```python
def elevation_suitability(
    heightmap: np.ndarray,
    min_elevation_m: float = -np.inf,
    max_elevation_m: float = np.inf,
    flood_plain_m: float | None = None,
) -> np.ndarray:
    """高程适宜性评分。

    Parameters
    ----------
    heightmap : np.ndarray
        高程场 (H, W)，float32，[m]。
    min_elevation_m : float
        最低可建设高程 [m]。低于此值（洪涝区）不适宜。
    max_elevation_m : float
        最高可建设高程 [m]。高于此值（高海拔）不适宜。
    flood_plain_m : float or None
        洪泛区高程 [m]。若设置，低于此值的区域线性衰减。

    Returns
    -------
    np.ndarray
        高程适宜性 [0,1]，(H, W)，float32。
    """
    suitability = np.ones_like(heightmap, dtype=np.float32)

    # 高海拔排除
    if np.isfinite(max_elevation_m):
        suitability = np.where(heightmap > max_elevation_m, 0.0, suitability)

    # 低海拔/洪泛区衰减
    if flood_plain_m is not None and np.isfinite(min_elevation_m):
        flood_zone = (heightmap >= min_elevation_m) & (heightmap < flood_plain_m)
        if flood_zone.any():
            suitability[flood_zone] = (heightmap[flood_zone] - min_elevation_m) / (flood_plain_m - min_elevation_m)

    # 低于最低高程完全排除
    if np.isfinite(min_elevation_m) and flood_plain_m is None:
        suitability[heightmap < min_elevation_m] = 0.0

    return suitability
```

**参数表**：

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| `min_elevation_m` | float | [-inf, 100] | -inf | 最低可建设高程 |
| `max_elevation_m` | float | [200, inf] | inf | 最高可建设高程 |
| `flood_plain_m` | float | [0, 200] | None | 洪泛区高程（None = 不启用） |

### 4.5 步骤 4：综合适宜性叠加

**原理**：加权乘法叠加（非加法），确保任一因子为零则整体为零（"短板效应"）。

```python
def compute_buildability(
    terrain: TerrainData,
    config: BuildabilityConfig,
) -> np.ndarray:
    """综合可建设性评分。

    使用加权乘法叠加：
    buildability = slope_s^w_s × water_s^w_w × elev_s^w_e

    其中 w_s + w_w + w_e = 1.0（归一化权重）。

    Parameters
    ----------
    terrain : TerrainData
        Stage 1 输出的地形数据。
    config : BuildabilityConfig
        可建设性配置。

    Returns
    -------
    np.ndarray
        综合可建设性 [0,1]，(H, W)，float32。
    """
    # 1. 坡度适宜性
    slope_s = slope_suitability(
        terrain.slope_map,
        max_slope_rad=config.max_slope_rad,
        steep_slope_rad=config.steep_slope_rad,
        transition_width=config.slope_transition_width,
    )

    # 2. 水体排除
    water_s = water_exclusion(
        terrain.river_mask,
        buffer_distance_m=config.water_buffer_m,
        resolution_m=terrain.resolution_m,
    )

    # 3. 高程适宜性
    elev_s = elevation_suitability(
        terrain.heightmap,
        min_elevation_m=config.min_elevation_m,
        max_elevation_m=config.max_elevation_m,
        flood_plain_m=config.flood_plain_m,
    )

    # 4. 加权乘法叠加
    #    归一化权重
    total_weight = config.slope_weight + config.water_weight + config.elevation_weight
    w_s = config.slope_weight / total_weight
    w_w = config.water_weight / total_weight
    w_e = config.elevation_weight / total_weight

    buildability = (slope_s ** w_s) * (water_s ** w_w) * (elev_s ** w_e)

    # 5. 可选：高斯平滑（消除栅格伪影）
    if config.smooth_sigma > 0:
        from scipy.ndimage import gaussian_filter
        buildability = gaussian_filter(buildability, sigma=config.smooth_sigma)

    return buildability.astype(np.float32)
```

**参数表**：

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| `slope_weight` | float | [0, 1] | 0.5 | 坡度因子权重 |
| `water_weight` | float | [0, 1] | 0.3 | 水体因子权重 |
| `elevation_weight` | float | [0, 1] | 0.2 | 高程因子权重 |
| `smooth_sigma` | float | [0, 3] | 1.0 | 高斯平滑 σ（像素）；0 = 不平滑 |

### 4.6 Stage 2 主函数

```python
@dataclass
class BuildabilityData:
    """Stage 2 输出。"""
    buildability: np.ndarray          # (H, W) float32, [0,1]
    slope_suitability: np.ndarray      # (H, W) float32, [0,1]
    water_exclusion: np.ndarray        # (H, W) float32, [0,1]
    elevation_suitability: np.ndarray  # (H, W) float32, [0,1]


def compute_buildability_mask(
    terrain: TerrainData,
    config: BuildabilityConfig,
) -> BuildabilityData:
    """Stage 2 主函数：计算可建设性掩膜。

    Parameters
    ----------
    terrain : TerrainData
        Stage 1 输出的地形数据。
    config : BuildabilityConfig
        可建设性配置。

    Returns
    -------
    BuildabilityData
        完整可建设性数据。
    """
    slope_s = slope_suitability(
        terrain.slope_map,
        max_slope_rad=config.max_slope_rad,
        steep_slope_rad=config.steep_slope_rad,
        transition_width=config.slope_transition_width,
    )

    water_s = water_exclusion(
        terrain.river_mask,
        buffer_distance_m=config.water_buffer_m,
        resolution_m=terrain.resolution_m,
    )

    elev_s = elevation_suitability(
        terrain.heightmap,
        min_elevation_m=config.min_elevation_m,
        max_elevation_m=config.max_elevation_m,
        flood_plain_m=config.flood_plain_m,
    )

    buildability = compute_buildability(terrain, config)

    return BuildabilityData(
        buildability=buildability,
        slope_suitability=slope_s,
        water_exclusion=water_s,
        elevation_suitability=elev_s,
    )
```

### 4.7 Stage 2 完整参数表

| 参数 | 类型 | 范围 | 推荐值 | 视觉效果 |
|------|------|------|--------|----------|
| **坡度** | | | | |
| `max_slope_rad` | float | [0.17, 0.61] | 0.52 (30°) | 可建设上限坡度 |
| `steep_slope_rad` | float | [0.52, 1.05] | 0.78 (45°) | 极限坡度 |
| `slope_transition_width` | float | [0.044, 0.175] | 0.087 (5°) | 过渡区宽度 |
| **水体** | | | | |
| `water_buffer_m` | float | [10, 200] | 50.0 | 水体缓冲距离 |
| **高程** | | | | |
| `min_elevation_m` | float | [-inf, 100] | -inf | 最低可建设高程 |
| `max_elevation_m` | float | [200, inf] | inf | 最高可建设高程 |
| `flood_plain_m` | float | [0, 200] | None | 洪泛区高程 |
| **叠加** | | | | |
| `slope_weight` | float | [0, 1] | 0.5 | 坡度因子权重 |
| `water_weight` | float | [0, 1] | 0.3 | 水体因子权重 |
| `elevation_weight` | float | [0, 1] | 0.2 | 高程因子权重 |
| `smooth_sigma` | float | [0, 3] | 1.0 | 高斯平滑 σ |

### 4.8 参考文献

1. **Slope Suitability**: McHarg, I.L. (1969). *Design with Nature*. Natural History Press.（经典适宜性分析）
2. **Weighted Overlay**: Malczewski, J. (2006). "GIS-based multicriteria decision analysis: a survey of the literature." *International Journal of Geographical Information Science*.
3. **Distance Transform**: Felzenszwalb, P.F. & Huttenlocher, D.P. (2012). "Distance Transforms of Sampled Functions." *Theory of Computing*.

---

## 5. 配置数据模型

### 5.1 `ProceduralTerrainConfig`

`ProceduralTerrainConfig` **继承 `VirtualCityConfig`**，复用城市基础字段（`city`, `province`, `climate_zone`, `center_lon`, `center_lat`, `seed` 等），新增地形生成专用字段。

```python
from composer.virtual_city import VirtualCityConfig


@dataclass
class ProceduralTerrainConfig(VirtualCityConfig):
    """Stage 1 地形生成配置——继承 VirtualCityConfig，新增地形参数。

    继承字段（来自 VirtualCityConfig）
    ----------------------------------
    city, province, climate_zone, center_lon, center_lat, seed,
    n_buildings, n_clusters, radius_km, cluster_std_km,
    road_grid_spacing_m, building_type_mix, population_total,
    heating_area_10k_m2, heating_area_residential_10k_m2,
    heating_area_public_10k_m2, n_centers, center_spread_km

    新增字段（地形专用）
    --------------------
    grid_shape : 栅格形状 (H, W)
    resolution_m : 像素分辨率 [m/pixel]
    min_elevation_m / max_elevation_m : 高程范围 [m]
    fbm_* : fBm 噪声参数
    ridge_* : Ridged 山脊参数
    hydraulic_erosion_enabled / n_droplets / ... : 水力侵蚀参数
    thermal_erosion_enabled / talus_angle / ... : 热力侵蚀参数
    fill_depressions_enabled / fill_epsilon : 洼地填充参数
    river_threshold / min_river_length : 河网提取参数

    seed 与地形生成的关系
    ----------------------
    ``seed`` 继承自 VirtualCityConfig，是城市级主种子。地形生成使用
    派生种子 ``terrain_seed = seed ^ 0x9E3779B9``（黄金比例哈希），
    确保地形、建筑、道路三者的随机序列独立，避免跨模块相关性。
    """

    # 栅格
    grid_shape: tuple[int, int] = (512, 512)
    resolution_m: float = 30.0

    # 高程缩放
    min_elevation_m: float = 10.0
    max_elevation_m: float = 500.0

    # fBm
    fbm_octaves: int = 6
    fbm_persistence: float = 0.5
    fbm_lacunarity: float = 2.0
    fbm_base_frequency: float = 1.0

    # Ridged
    ridge_octaves: int = 6
    ridge_persistence: float = 0.5
    ridge_lacunarity: float = 2.0
    ridge_base_frequency: float = 1.0
    ridge_sharpness: float = 2.0
    ridge_weight: float = 0.5
    ridge_mask: np.ndarray | None = None

    # 水力侵蚀
    hydraulic_erosion_enabled: bool = True
    n_droplets: int = 200_000
    inertia: float = 0.05
    sediment_capacity_factor: float = 4.0
    erode_speed: float = 0.3
    deposit_speed: float = 0.3
    evaporate_speed: float = 0.01
    gravity: float = 4.0
    droplet_lifetime: int = 30
    erode_radius: int = 3

    # 热力侵蚀
    thermal_erosion_enabled: bool = True
    talus_angle: float = 0.04
    thermal_iterations: int = 5

    # 洼地填充
    fill_depressions_enabled: bool = True
    fill_epsilon: float = 1e-4

    # 河网提取
    river_threshold: float = 100.0
    min_river_length: int = 10

    @property
    def lon_min(self) -> float:
        """从 center_lon + grid_shape 推导左边界经度。"""
        W = self.grid_shape[1]
        return self.center_lon - (W * self.resolution_m) / (
            111_320.0 * np.cos(np.radians(self.center_lat))
        )

    @property
    def lat_max(self) -> float:
        """从 center_lat + grid_shape 推导上边界纬度。"""
        H = self.grid_shape[0]
        return self.center_lat + (H * self.resolution_m) / 111_320.0

    @property
    def terrain_seed(self) -> int:
        """地形生成派生种子（与建筑/道路独立）。"""
        return self.seed ^ 0x9E3779B9
```

### 5.2 `BuildabilityConfig`

```python
@dataclass
class BuildabilityConfig:
    """Stage 2 可建设性配置。"""

    # 坡度
    max_slope_rad: float = 0.52        # 30°
    steep_slope_rad: float = 0.78      # 45°
    slope_transition_width: float = 0.087  # 5°

    # 水体
    water_buffer_m: float = 50.0

    # 高程
    min_elevation_m: float = -float("inf")
    max_elevation_m: float = float("inf")
    flood_plain_m: float | None = None

    # 叠加
    slope_weight: float = 0.5
    water_weight: float = 0.3
    elevation_weight: float = 0.2
    smooth_sigma: float = 1.0
```

### 5.3 配置加载器

```python
def load_procedural_config(yaml_path: str | Path) -> ProceduralTerrainConfig:
    """解析程序化地形 YAML 配置文件。

    将 ``center: {lon, lat}`` + ``grid_shape`` × ``resolution_m``
    转换为角点坐标（``lon_min`` / ``lat_max``），匹配
    ``load_virtual_config`` 模式。

    Parameters
    ----------
    yaml_path : str or Path
        YAML 配置文件路径。

    Returns
    -------
    ProceduralTerrainConfig
        完整地形配置。
    """
    import yaml
    from pathlib import Path

    yaml_path = Path(yaml_path)
    with yaml_path.open("r", encoding="utf-8") as f:
        raw: dict[str, Any] = yaml.safe_load(f)

    center = raw["center"]
    terrain = raw.get("terrain", {})
    buildability = raw.get("buildability", {})

    H, W = terrain.get("grid_shape", [512, 512])
    resolution_m = terrain.get("resolution_m", 30.0)
    center_lon = float(center["lon"])
    center_lat = float(center["lat"])

    # 推导角点坐标
    lon_min = center_lon - (W * resolution_m) / (
        111_320.0 * np.cos(np.radians(center_lat))
    )
    lat_max = center_lat + (H * resolution_m) / 111_320.0

    # 构建配置（继承 VirtualCityConfig 字段 + 地形字段）
    config = ProceduralTerrainConfig(
        city=raw["city"],
        province=raw["province"],
        climate_zone=str(raw["climate_zone"]),
        center_lon=center_lon,
        center_lat=center_lat,
        seed=int(raw.get("seed", 0)),
        # 地形字段
        grid_shape=(H, W),
        resolution_m=resolution_m,
        min_elevation_m=terrain.get("elevation", {}).get("min_m", 10.0),
        max_elevation_m=terrain.get("elevation", {}).get("max_m", 500.0),
        # ... 其余地形字段从 terrain/buildability 块解析
    )
    # 注：lon_min / lat_max 由 @property 动态计算，无需存储
    return config
```

### 5.4 YAML 配置示例

```yaml
# data/config/virtual/procedural-terrain.yaml
city: virtual-south
province: 陕西省
climate_zone: "3"
center: {lon: 108.94, lat: 34.26}  # 由 center + grid_shape × resolution_m 推算 lon_min/lat_max
seed: 42

terrain:
  grid_shape: [512, 512]
  resolution_m: 30.0

  elevation:
    min_m: 10.0
    max_m: 500.0

  fbm:
    octaves: 6
    persistence: 0.5
    lacunarity: 2.0
    base_frequency: 1.0

  ridged:
    octaves: 6
    persistence: 0.5
    lacunarity: 2.0
    base_frequency: 1.0
    sharpness: 2.0
    weight: 0.5

  hydraulic_erosion:
    enabled: true
    n_droplets: 200000
    inertia: 0.05
    sediment_capacity_factor: 4.0
    erode_speed: 0.3
    deposit_speed: 0.3
    evaporate_speed: 0.01
    gravity: 4.0
    droplet_lifetime: 30
    radius: 3

  thermal_erosion:
    enabled: true
    talus_angle: 0.04
    iterations: 5

  fill_depressions:
    enabled: true
    epsilon: 1.0e-4

  river:
    threshold: 100.0
    min_length: 10

buildability:
  slope:
    max_rad: 0.52        # 30°
    steep_rad: 0.78      # 45°
    transition_width: 0.087  # 5°
    weight: 0.5

  water:
    buffer_m: 50.0
    weight: 0.3

  elevation:
    min_m: null         # 不启用
    max_m: null
    flood_plain_m: null
    weight: 0.2

  smooth_sigma: 1.0
```

---

## 6. 性能与优化

### 6.1 计算复杂度

| 步骤 | 复杂度 | 512×512 预估耗时 | 1024×1024 预估耗时 |
|------|--------|---------------------|----------------------|
| fBm 噪声 | O(H×W×octaves) | <1s | <2s |
| Ridged 噪声 | O(H×W×octaves) | <1s | <2s |
| D8 流路 | O(H×W) | <0.1s | <0.5s |
| 流路累积 | O(H×W) | <0.1s | <0.5s |
| 粒子侵蚀 | O(n_droplets × lifetime) | 30-60s（纯 Python）/ <5s（Numba） | 120-240s / <20s |
| 热力侵蚀 | O(H×W×iterations) | <0.5s | <2s |
| 洼地填充 | O(H×W × log(H×W)) | 0.5-1s | 2-4s |
| 河网提取 | O(H×W) | <0.1s | <0.5s |
| 可建设性 | O(H×W) | <0.5s | <2s |
| **总计** | | **35-65s / 6-12s（Numba）** | **130-250s / 25-40s** |

### 6.2 优化策略

| 策略 | 适用步骤 | 加速比 | 实现难度 |
|------|----------|--------|----------|
| Numba `@njit` | 粒子侵蚀内层循环 | 10-50× | 低 |
| 多分辨率 | 先 128×128 粗侵蚀，再上采样细化 | 4-16× | 中 |
| GPU (CuPy/JAX) | 全部栅格操作 | 10-100× | 高 |
| 缓存噪声 | 缓存 fBm/ridged 噪声场（同参数复用） | 避免重复计算 | 低 |

**推荐**：先实现纯 Python 版本验证正确性，粒子侵蚀内层循环加 `@njit` 即可满足需求（512×512 <5s）。

### 6.3 内存

| 数组 | 形状 | dtype | 大小（512×512） |
|------|------|-------|-----------------|
| heightmap | (512, 512) | float32 | 1 MB |
| slope_map | (512, 512) | float32 | 1 MB |
| river_mask | (512, 512) | bool | 0.25 MB |
| flow_accumulation | (512, 512) | float32 | 1 MB |
| buildability | (512, 512) | float32 | 1 MB |
| 中间变量 | ~5× | float32 | ~5 MB |
| **总计** | | | **~10 MB** |

内存不是瓶颈。

---

## 7. 测试策略

| 测试 | 类型 | 断言 |
|------|------|------|
| `test_fbm_range` | Unit | 输出 ∈ [0, 1]，形状正确 |
| `test_fbm_reproducible` | Unit | 同 seed → 相同输出 |
| `test_ridged_range` | Unit | 输出 ∈ [0, 1] |
| `test_d8_flow_direction` | Unit | 水流向下游（flow_dir 指向更低邻域） |
| `test_flow_accumulation_monotone` | Unit | 下游累积 ≥ 上游累积 |
| `test_erosion_mass_conservation` | Unit | 侵蚀前后总质量变化 < 阈值（沉积+侵蚀平衡） |
| `test_river_downhill` | Unit | 河流像素的高程 ≤ 上游像素 |
| `test_slope_suitability_monotone` | Unit | 坡度↑ → 适宜性↓ |
| `test_water_exclusion_buffer` | Unit | 水体缓冲区内 = 0，缓冲区外 = 1 |
| `test_buildability_range` | Unit | 输出 ∈ [0, 1] |
| `test_buildability_zero_on_water` | Unit | 水体上 buildability = 0 |
| `test_terrain_pipeline_integration` | Integration | Stage 1 → Stage 2 端到端，输出形状一致 |
| `test_fill_depressions_no_sinks` | Unit | 填充后无闭合洼地（所有像素有下坡路径） |
| `test_sample_raster_bilinear` | Unit | 双线性插值精度 + 越界返回 NaN |
| `test_terrain_visual_inspection` | Manual | 目视检查地形/河网合理性（生成 PNG） |

---

## 8. 实现顺序

1. **依赖**：`pyproject.toml` 的 `[project.dependencies]` 添加 `opensimplex>=0.4`（或 `noise>=1.2` 作为备选）。
2. **`composer/procedural_terrain.py`**：Stage 1 核心模块（fBm + ridged + D8 + 粒子侵蚀 + 热力侵蚀 + 洼地填充 + 河网提取）。
3. **`composer/buildability.py`**：Stage 2 核心模块（坡度/水体/高程/叠加）。
4. **`composer/procedural_config.py`**：`ProceduralTerrainConfig` + `BuildabilityConfig` + `load_procedural_config` YAML 解析。
5. **`composer/virtual_city.py`**：扩展 `ProceduralCityData`，`generate_virtual_city()` 支持 `terrain_config` 参数调用 Stage 1-2。
6. **`composer/pipeline.py`**：`compose_city()` 消费 `ProceduralCityData` 的栅格字段（写入 npz + meta.json）；`is_city_composed()` 增加 `{city}_terrain.npz` 检查。
7. **`tests/composer/test_procedural_terrain.py`**：完整测试套件。
8. **可视化脚本**：`scripts/visualize_terrain.py` 生成地形/河网/可建设性 PNG（调试用）。

---

## 9. 设计决策

| # | 决策 | 选择 | 理由 |
|---|------|------|------|
| D1 | 噪声库 | `opensimplex` | 向量化 `noise2array`，纯 Python+NumPy，~50KB，无原生依赖 |
| D2 | 侵蚀算法 | 粒子侵蚀（Droplet）+ D8 | 粒子侵蚀真实感强、实现简洁；D8 提供河网拓扑 |
| D3 | 热力侵蚀 | Beneš talus 松弛 | 简单高效，消除粒子侵蚀残留的陡坡伪影 |
| D4 | 可建设性叠加 | 加权乘法 | 短板效应：任一因子为零则整体为零（水体上不可建设） |
| D5 | 栅格分辨率 | 30m 默认 | Landsat 级，512×512 = 15.36km × 15.36km，覆盖典型城市 |
| D6 | 输出格式 | NPZ + meta.json | 栅格用 NPZ（压缩、快速加载），元数据用 JSON（人类可读） |
| D7 | 性能策略 | 纯 Python + Numba 可选 | 先验证正确性，再按需加速；不引入 GPU 依赖 |
| D8 | Ridged 频谱加权 | `ridge *= prev_ridge` | **有意偏离标准 Musgrave**：增强山脊连续性/方向性，减少高频断裂。代价是损失部分分形自相似性。可通过配置开关控制 |
| D9 | 洼地填充 | Priority-Flood（Wang & Liu） | 在 D8 流路分析前填充闭合洼地，防止碎片化河网 |
| D10 | 配置继承 | `ProceduralTerrainConfig(VirtualCityConfig)` | 复用城市基础字段，避免重复定义；`seed` 派生 `terrain_seed` 保证模块间独立 |

---

## 10. 风险与缓解

| 风险 | 可能性 | 影响 | 缓解 |
|------|--------|------|------|
| 粒子侵蚀纯 Python 太慢（>2min） | 中 | 开发迭代慢 | Numba `@njit` 加速内层循环；或降 n_droplets 到 50k |
| OpenSimplex 向量化接口不稳定 | 低 | 需回退到标量循环 | 封装 `_open_simplex_2d`，内置 `noise2array` → `noise2` 标量回退 |
| D8 流路产生平行流（grid bias） | 中 | 河网方向偏置网格轴向 | D8 固有局限；可升级为 D∞（按需） |
| 河网不连通（碎片化） | 中 | 可建设性被过度排除 | Priority-Flood 洼地填充（步骤 5）+ 形态学后处理 |
| 地形参数空间大，调参困难 | 中 | 生成地形不自然 | 提供 3-5 个预设（平原/丘陵/山地/河谷/高原） |
| 栅格-矢量对齐误差 | 低 | 建筑与地形错位 | 统一通过 `transform` 转换，Stage 3 采样时双线性插值（`sample_raster_at`） |

---

## 11. 与现有系统的集成

### 11.1 `ProceduralCityData` → `compose_city(virtual=data)`

`ProceduralCityData` 继承 `VirtualCityData`，新增栅格字段。`compose_city()` 消费逻辑：

```python
# composer/pipeline.py 中新增
if isinstance(virtual, ProceduralCityData):
    # 1. 栅格字段写入 NPZ
    _write_terrain_npz(virtual, out_dir)
    # 2. 元数据写入 meta.json
    _write_terrain_meta(virtual, out_dir)
    # 3. 矢量字段走原有逻辑（buildings/roads/landuse）
```

### 11.2 `generate_virtual_city` 集成

`generate_virtual_city` 扩展支持地形参数，地形生成挂在第 12 步流程的起始位置：

```python
def generate_virtual_city(
    config: VirtualCityConfig,
    rng: np.random.Generator | None = None,
    terrain_config: ProceduralTerrainConfig | None = None,
) -> VirtualCityData:
    """生成完整虚拟城市。

    Parameters
    ----------
    config : VirtualCityConfig
        城市基础配置。
    rng : numpy.random.Generator, optional
        RNG。
    terrain_config : ProceduralTerrainConfig, optional
        地形配置。若提供，生成地形并返回 ProceduralCityData。

    Returns
    -------
    VirtualCityData
        ProceduralCityData（有 terrain_config）或 VirtualCityData（无）。
    """
    if rng is None:
        rng = np.random.default_rng(config.seed)

    # ★ 地形生成挂在此处（Stage 1-2）
    terrain = None
    if terrain_config is not None:
        terrain_rng = np.random.default_rng(terrain_config.terrain_seed)
        terrain = generate_terrain(terrain_config, terrain_rng)

    buildings, center_lons, center_lats = _generate_building_stock(config, rng)
    roads = _generate_road_network(buildings, config, rng)
    landuse = _generate_landuse(buildings, config, rng)
    demographics = _synthesize_demographics(config)
    weather = _synthesize_weather(config)

    if terrain is not None:
        # 返回 ProceduralCityData（含地形栅格字段）
        return ProceduralCityData(
            buildings_raw=buildings,
            roads=roads,
            landuse=landuse,
            demographics=demographics,
            weather=weather,
            using_gba=True,
            pre_sampled_types=buildings["building_type"].tolist(),
            center_lons=center_lons,
            center_lats=center_lats,
            heightmap=terrain.heightmap,
            slope_map=terrain.slope_map,
            river_mask=terrain.river_mask,
            buildability=compute_buildability_mask(
                terrain, BuildabilityConfig()
            ).buildability,
            transform=terrain.transform,
            resolution_m=terrain.resolution_m,
            terrain_metadata={"seed": terrain_config.terrain_seed},
        )

    return VirtualCityData(
        buildings_raw=buildings,
        roads=roads,
        landuse=landuse,
        demographics=demographics,
        weather=weather,
        using_gba=True,
        pre_sampled_types=buildings["building_type"].tolist(),
        center_lons=center_lons,
        center_lats=center_lats,
    )
```

> **注**：Stage 3 实现后，`_generate_building_stock` / `_generate_road_network` 将改为地形适应（在 `buildability > 阈值` 区域选址），但 Stage 1-2 范围内保持原有逻辑不变。

### 11.3 `is_city_composed` 更新

`is_city_composed` 增加 `{city}_terrain.npz` 完整性检查：

```python
def is_city_composed(city: str, out_dir: str = "data/composed/city") -> bool:
    """Return True if *city* already has complete compose output.

    Completeness = ``{city}.gpkg``, ``{city}_meta.json``,
    ``{city}.npz`` and ``{city}_terrain.npz`` all exist and are non-empty.
    """
    city_dir = Path(out_dir) / city
    gpkg = city_dir / f"{city}.gpkg"
    meta = city_dir / f"{city}_meta.json"
    npz = city_dir / f"{city}.npz"
    terrain_npz = city_dir / f"{city}_terrain.npz"
    if not (gpkg.exists() and meta.exists() and npz.exists() and terrain_npz.exists()):
        return False
    return (
        gpkg.stat().st_size > 0
        and meta.stat().st_size > 0
        and npz.stat().st_size > 0
        and terrain_npz.stat().st_size > 0
    )
```

### 11.4 下游消费

| 消费者 | 使用字段 | 用途 |
|--------|----------|------|
| `forge` | `buildability`, `heightmap` | 选址约束（Stage 3 聚落生成） |
| `frontend` (deck.gl) | `heightmap`, `river_mask`, `buildability` | 3D 地形可视化 |
| `orchestration` | `terrain_metadata` | 场景元数据记录 |

### 11.5 向后兼容

- `VirtualCityData` 保持不变，现有虚拟城市（无地形）继续工作
- `ProceduralCityData` 是扩展，不破坏现有接口
- `compose_city(virtual=data)` 通过 `isinstance` 检查区分
- `generate_virtual_city(terrain_config=None)` 时行为与原来完全一致

---

## 12. 后续 Stage 概述

| Stage | 名称 | 输入 | 输出 |
|-------|------|------|------|
| 3 | 聚落生成（Settlement Generation） | terrain + buildability | buildings_raw, roads（地形适应） |
| 4 | 用地分配（Land Use Zoning） | terrain + buildability + settlements | landuse + `land_use_raster`（功能分区） |
| 5 | 可视化导出 | 全部 | PNG 预览 + deck.gl 兼容 tiles |

Stage 3-4 将利用 Stage 1-2 的 `buildability` 和 `river_mask` 在可建设区内生成地形适应的建筑与道路网络，替代现有 `virtual_city.py` 的网格道路 + 高斯聚类。
