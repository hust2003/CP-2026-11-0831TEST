# 西安 S3 一级网语义重分区——实测报告

> 2026-08-07. S3 spec v2（substation 锚定后处理 + 粒度 50-100 + 分区质量诊断）在西安的实证：
> 543,275 栋建筑 × 1,943 个 substation 锚点。全部数字来自
> `data/derived/zone_report/西安/zone_report{,_full}.json`（`scripts/zone_repartition.py`）。

---

## 1. 方法

```
OPTICS 分区（全量 543,275 点走 sbatch；降采样 ≤ 10 万点调试直跑）→
每个 OPTICS 簇分配最近 substation 锚点（KDTree，1,943 站 centroid）→
按最近锚点合并簇（锚定唯一性优先）→ 超粒度上限再最近邻合并 →
距离超界诊断（zone 质心→最近锚点 > 2 km 报警，界值钉死）
```

- 粒度上限：`recommended_max_zones(543275) = 54`（`_BUILDINGS_PER_ZONE = 10_000`，`_MAX_ZONES = 100`）
- OPTICS 参数钉死：`min_samples=20, xi=0.05, max_eps=3000 m`（spec §D5）
- 降采样：`grid_downsample`（50 m UTM 网格胞均值，自适应加倍至 ≤ 10 万代表点）
- 运行：全量 54 万点 sbatch（job 3397，16 CPU，`sbatch scripts/sbatch_zone_repartition.sh`）；
  降采样调试直跑（spec v2 §4.3）

## 2. 结果（降采样 48,523 代表点）

| 指标 | 值 |
|---|---|
| n_zones | **54**（区间 50-100 ✓） |
| 每 zone 建筑数 | min 1,808 / max 58,932 / mean 10,061 / median 5,280 |
| 每 zone 供热面积 | min 1.08 km² / max 52.10 km² / mean 9.61 km²（floor area proxy） |
| 站归属一致性 | 1,943 站全部入 zone；每 zone 10-148 站，mean 36.0；**无空 zone** |
| 质心→锚点距离 | min 23 m / max 1,371 m / mean 598 m / p90 1,054 m；**超界 0 个**（< 2 km 界值） |
| 时间 | 降采样 1.4 s + 分区 **707 s**（≈ 11.8 min，机器高负载下） |

## 3. 结果（全量 543,275 点，sbatch job 3397，exit 0）

| 指标 | 值 |
|---|---|
| n_zones | **54**（区间 50-100 ✓） |
| 每 zone 建筑数 | min 5,621 / max 24,447 / mean 10,061 / median 9,856（比降采样版更均衡：max 2.4× target vs 降采样 5.9×） |
| 每 zone 供热面积 | min 0.59 km² / max 29.69 km² / mean 9.61 km² |
| 站归属一致性 | 1,943 站全部入 zone；每 zone 8-97 站，mean 36.0；**无空 zone** |
| 质心→锚点距离 | min 119 m / max 1,383 m / mean 512 m / p90 865 m；**超界 0 个** |
| 时间 | **分区 9,972 s（≈ 2 h 46 min，16 CPU，机器高负载）** —— spec §4.3 必填实测记录 |


> 追溯注记：job 3397 运行的是 `59deb08`（UTM 推断修复）**之前**的脚本——两种 UTM zone 推断
> 均得 zone 49N、质心计算相同，结果等同；修复仅消除 geographic-CRS centroid 警告并增强鲁棒性。
降采样 vs 全量结论一致（54 zone / 0 超界），全量版 zone 规模分布显著更均匀——
降采样（50 m 胞均值）保留密度质量但抹平了局部密度差异。

## 4. 验收对照（spec §4）

| 验收项 | 状态 |
|---|---|
| 1. 50-100 zone，锚定语义成立 | ✅ 54 zone；每 zone 关联热力站片区（8-148 站/zone，无空 zone） |
| 2. 诊断报告产出（规模/归属/距离） | ✅ `zone_report{,_full}.json` 三节齐全 |
| 3. 分区时间实测记录（全量走 sbatch） | ✅ 全量 9,972 s（job 3397）；降采样 707 s |
| 4. 既有 composer 测试回归绿 | ✅ `tests/composer/` 111 passed |

## 5. 复现

```bash
# 全量 54 万点（sbatch）
sbatch scripts/sbatch_zone_repartition.sh
# 降采样 ≤ 10 万点（调试直跑允许）
uv run python scripts/zone_repartition.py --city 西安
# 产出
data/derived/zone_report/西安/zone_report.json        # 降采样
data/derived/zone_report/西安/zone_report_full.json   # 全量
```
