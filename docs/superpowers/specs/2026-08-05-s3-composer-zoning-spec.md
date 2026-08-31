# S3 Spec — composer 一级网语义分区：热源锚定 + 粒度升级

> 日期: 2026-08-05 | 修订: v2（审阅修订：锚点数据源改 substation centroid、OPTICS 无种子点
> 机制改后处理锚定、界值钉死、sbatch 硬约束）| 依赖: 无（可先行）

## 1. 目标

把 composer 分区从"纯建筑密度 OPTICS"升级为**一级网语义分区**：热源/热力站锚定分区，
粒度从 13-20 zone 提升至 50-100，输出分区质量诊断。为 S1 重构后的 LP 提供
更细粒度、工程语义正确的输入（显式管段流 O(n) 线性规模使 50-100 节点可行）。

## 2. 事实基础（2026-08-05 实证）

- composer/zone_partition.py：OPTICS 空间聚类 + 最近邻合并，`_MAX_ZONES = 20`，
  `recommended_max_zones(n_buildings)` = clamp(n/BUILDINGS_PER_ZONE=40_000, MIN, MAX)
- xian：543,275 栋建筑 → 13 zone（543275/40000≈13.58→13）
- **锚点数据（P1 修正）**：`西安_legacy_meta.json` 的 `existing_sources` 是 zone→tech→MW
  键值**无坐标**；全部场景 `spatial.heat_source_sites` **为空**。**唯一带坐标锚点是
  1943 个 substation 的 centroid**（legacy_meta 每站含 centroid_lon/lat——实证）
- sklearn OPTICS **无种子点机制**（P2）——"种子点增强"不可直接实现，改后处理锚定
- 风险：54 万点 OPTICS 计算量；用户 CLAUDE.md 硬约束：大规模计算必须 sbatch

## 3. 规格

### 3.1 锚定机制（后处理锚定流程，非种子点）

```
OPTICS 分区（现状，54 万点 → 网格化降采样 ≤10 万点后跑，采样率参数化）→
每个 OPTICS 簇分配最近 substation 锚点（KDTree，1943 站 centroid）→
按最近锚点合并簇（保证锚定语义 + 粒度上限双目标：每 zone 锚定唯一/少数热力站服务片区）
→ 距离超界诊断（zone 质心到最近锚点 > 2 km 报警，P2 界值钉死）
```

- 与粒度上限的协同：合并目标 = 50-100 zone（_MAX_ZONES 20→100，参数化）+ 锚定唯一性
- 输出物格式声明（P2）：沿用现有 pipeline 的 `buildings` 图层 `zone_id` + `pipe_candidates`
  图层（zone_partition.py docstring 已定义）——S2 的 scenario_builder 消费方式不变

### 3.2 粒度升级

- `_MAX_ZONES`：20 → 100（参数化，SLURM 实验变量）；`recommended_max_zones` 重校准
- 降采样：建筑质心网格化（≤10 万点）——计算量降 5 倍；`_default_n_jobs()`
  （zone_partition.py:62-86）已内置 SLURM 分配感知

### 3.3 分区质量诊断（新模块）

- 输出：zone 规模分布（面积/建筑数/负荷）、热力站归属一致性（1943 站 → zone 归属，
  每 zone 站数分布）、zone 质心到最近锚点距离分布（界值 2 km）
- 用途：S4 SLURM 实验的"聚合误差"指标基础

## 4. 验收标准

1. xian 重分区 50-100 zone（粒度参数可调），锚定语义成立（每 zone 关联热力站片区）
2. 诊断报告产出（规模分布/站归属/距离分布）
3. 分区时间必填实测记录（P2 修正：**全量 54 万点重分区走 sbatch；降采样 ≤10 万点的
   调试性运行可直跑**——删除"或 <10 分钟"绕过口子）
4. 既有 composer 测试回归绿（zone_partition/legacy 相关）
