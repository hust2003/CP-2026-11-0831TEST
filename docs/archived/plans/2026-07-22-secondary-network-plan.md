# 二次网（建筑级管网）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 composed GPKG 中新增 `secondary_network` layer，实现道路 MST 干管 + 建筑垂直接入的二次网生成。

**Architecture:** 对每个供热分区（OPTICS 聚类），将 OSM 道路中心线构建为图（节点=道路端点/交点，边=道路段），从分区质心出发计算 MST 选出干管道路，每栋建筑垂直连到最近干管段。

**Tech Stack:** scipy.sparse.csgraph.minimum_spanning_tree, sklearn.OPTICS, shapely.ops.nearest_points, composer.zone_partition

---

## 设计规格

参见: `docs/superpowers/specs/2026-07-22-secondary-network-design.md`

## 实现状态：✅ 已完成

所有功能已在 `scripts/compose_cmab.py` 中实现并通过西安测试验证。

### 已完成的组件

| 组件 | 函数 | 状态 |
|------|------|------|
| zone_id 分配 | `_assign_zones()` | ✅ 复用 composer.zone_partition.OPTICS |
| 道路图构建 | `_build_road_graph()` | ✅ 提取节点+边+长度 |
| MST 干管选择 | `_road_mst()` | ✅ scipy minimum_spanning_tree |
| 建筑垂直接入 | `_perpendicular_connections()` | ✅ shapely nearest_points |
| 二次网生成器 | `generate_secondary_network()` | ✅ 整合以上组件 |
| GPKG 输出 | `compose_city()` 扩展 | ✅ 新增 secondary_network layer |

### 验证结果（西安）

```
buildings             :    148,952 rows
road_network          :     51,860 rows
land_use              :     53,173 rows
secondary_network     :    643,308 rows
  ├── main (道路干管):    501,471 segments, 19,136 km
  └── service (建筑支管): 141,837 segments, 11,603 km
Total length: 30,739 km
Zones: 4
```

### 输出 GPKG 结构

```
{city}.gpkg
├── buildings          (CMAB 建筑 + zone_id + 围护结构)
├── road_network       (OSM 路网)
├── land_use           (OSM 用地)
└── secondary_network  (二次网: 干管 + 支管)
    ├── pipe_id        : int
    ├── pipe_type      : 'main' | 'service'
    ├── from_node      : str
    ├── to_node        : str
    ├── from_building_id : int (仅支管)
    ├── length_m       : float
    ├── zone_id        : int
    └── geometry       : LineString (EPSG:4326)
```

## 运行命令

```bash
# 全部 7 城市
uv run --group composer python scripts/compose_cmab.py --force

# 指定城市
uv run --group composer python scripts/compose_cmab.py --cities 西安 成都 --force
```

## 关键文件

| 文件 | 说明 |
|------|------|
| `scripts/compose_cmab.py` | 主编排脚本（含二次网生成） |
| `data/processed/cmab/cities/{city}.gpkg` | CMAB 城市建筑数据 |
| `data/composed/cmab/{city}/{city}.gpkg` | 输出（含 secondary_network layer） |
| `composer/zone_partition.py` | 复用 OPTICS 聚类函数 |
