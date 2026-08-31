# 二次网（建筑级管网）设计

## Context

当前 composed GPKG 只有**一次网**（分区间骨干管，Delaunay 连接 zone 质心），缺少**二次网**（分区内建筑级支管）。用户需要在地图上展示逐建筑管网，且要求沿道路敷设（工程实际做法）。

## 设计方案

### 拓扑：道路 MST + 建筑垂直接入

```
道路 MST 选出的干管（粗线）
        │     │
   ○    │  ○  │    ○  ← 建筑支管（垂直）
   │    │  │  │    │
   ▼    ▼  ▼  ▼    ▼
═══╪═════╪══╪═════╪════  ← 道路干管
   ▲    ▲  ▲  ▲    ▲
   │    │  │  │    │
   ○    ○  ○  ○    ○  ← 建筑支管（垂直）
```

**核心思路**：
1. 分区内道路中心线构建图（节点=道路端点/交点，边=道路段）
2. 从 zone 质心出发，在道路图上计算 MST → 选出铺管的道路
3. 每栋建筑垂直连到最近干管段

### 为什么选道路 MST 而不是全铺道路

| | 全铺道路 | 道路 MST |
|---|---------|---------|
| 管长 | 高估 ~20% | 接近实际 |
| 工程性 | 过度敷设 | 经济合理 |
| 复杂度 | 简单 | 中等（已有 OSM 路网，不难） |

用户指出"建筑到道路的连接是固定成本，优化空间小"——因此道路 MST 选出最优干管路径，建筑支管作为固定接入成本。

## 实现步骤

### Step 1: 道路图构建（per zone）

```python
# 输入：zone 内道路 GeoDataFrame（LineString, EPSG:4326）
# 输出：道路图 G = (nodes, edges)

1. 提取所有道路端点和交点 → 节点集合
2. 每条道路段 → 边（带 length_m 权重）
3. 去重 + 建立节点索引
```

### Step 2: MST 干管选择（per zone）

```python
# 输入：道路图 + zone 质心
# 输出：MST 选中的道路段

1. 找 zone 质心最近道路节点 → 作为根
2. 在道路图上计算 MST（从根出发的广度优先）
3. 选中边 = 二次网干管
```

### Step 3: 建筑垂直接入

```python
# 输入：zone 内建筑 + MST 干管
# 输出：建筑支管 LineString

1. 每栋建筑质心 → 投影到最近干管段
2. 垂线段 = 建筑支管（from_building_id, length_m）
```

### Step 4: 输出

新增 `secondary_network` layer：

```
secondary_network:
  - pipe_id        : int    (管段唯一ID)
  - pipe_type      : str    ('main'=干管 / 'service'=建筑接入支管)
  - from_node      : str    (起始节点)
  - to_node        : str    (终止节点)
  - from_building_id : int  (仅支管：建筑ID)
  - length_m       : float  (管段长度)
  - zone_id        : str    (所属分区)
  - geometry       : LineString (EPSG:4326)
```

## zone_id 分配

CMAB buildings 当前无 zone_id。复用 `composer/zone_partition.py` 的 OPTICS 聚类：

1. 投影到 UTM
2. OPTICS(min_samples=20, xi=0.05, max_eps=3000)
3. merge_small_zones → ≤ recommended_max_zones(n_buildings)
4. 赋值 `buildings["zone_id"] = labels`

## 输出 GPKG 最终结构

```
{city}.gpkg
├── buildings          (CMAB 建筑 footprint + zone_id)
├── road_network       (OSM 路网)
├── land_use           (OSM 用地)
├── pipe_candidates    (一次网: zone 质心 Delaunay)
└── secondary_network  (二次网: 道路 MST 干管 + 建筑支管)  ← 新增
```

## 关键依赖

- `scipy.sparse.csgraph.minimum_spanning_tree` — MST
- `scipy.spatial.cKDTree` / `shapely.ops.nearest_points` — 建筑到道路投影
- `sklearn.cluster.OPTICS` — 分区聚类
- `composer.zone_partition` — 复用 OPTICS + merge 函数

## 验证

```bash
uv run --group composer python scripts/compose_cmab.py --cities 西安 --force

# 验证
uv run --group composer python -c "
import geopandas as gpd
gdf = gpd.read_file('data/composed/cmab/西安/西安.gpkg', layer='secondary_network')
print(f'Total: {len(gdf):,} segments, {gdf.length_m.sum()/1000:.1f} km')
print(gdf.groupby('pipe_type').agg({'length_m': ['count','sum']}))
"
```
