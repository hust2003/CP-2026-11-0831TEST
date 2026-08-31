# S3 composer 一级网语义分区 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** composer 分区升级为热力站锚定（substation centroid 后处理锚定）+ 粒度 50-100（S3 spec v2）。

**Architecture:** 权威规格 docs/superpowers/specs/2026-08-05-s3-composer-zoning-spec.md（v2）。依赖无（可先行，与 S1 并行）。实证：唯一带坐标锚点 = 1943 个 substation centroid（legacy_meta）；sklearn OPTICS 无种子点 → 后处理锚定。

**Tech Stack:** Python / sklearn OPTICS / KDTree / geopandas / pytest / ruff / mypy --strict

---

### Task 1: 后处理锚定流程

**Files:** Modify: `composer/zone_partition.py`；Test: `tests/composer/test_zone_partition.py`（或新增 test_anchor）

- [ ] **Step 1: Write failing test** — 构造合成点集 + 锚点：OPTICS 分区后按最近锚点合并，断言每 zone 锚定唯一/少数锚点、无超界（界值 2 km）

```python
def test_anchor_merge_keeps_zone_count_within_limit(pts, anchors):
    result = partition_with_anchors(pts, anchors, max_zones=5)
    assert len(result.zones) <= 5
    for z in result.zones:
        assert distance(z.centroid, z.anchor) <= 2000  # 界值钉死（spec v2）
```

- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — `partition_with_anchors`：OPTICS（现有逻辑）+ KDTree 锚点分配 + 按锚点合并簇（先锚定语义后粒度上限，双目标：合并目标 = 锚点唯一性优先，超粒度再按最近邻合并）+ 距离超界诊断输出
- [ ] **Step 4: Run to verify pass** — 全绿
- [ ] **Step 5: Commit** — `feat(composer): substation-anchored zone merge post-process (S3 T1)`

---

### Task 2: 粒度升级与降采样

**Files:** Modify: `composer/zone_partition.py`（`_MAX_ZONES` 20→100、`recommended_max_zones` 重校准、质心网格化降采样 ≤10 万点）；Test: 粒度参数化测试

- [ ] **Step 1: Write failing test** — `recommended_max_zones(543275)` 建议 ≥50；`_MAX_ZONES` 参数化可达 100
- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — 常量与校准更新 + 降采样（网格化质心，采样率参数化，`_default_n_jobs()` SLURM 感知保持）
- [ ] **Step 4: Run to verify pass** — 既有 zone_partition 测试回归（粒度默认值变化影响的断言同步更新）
- [ ] **Step 5: Commit** — `feat(composer): zone-count scaling to 50-100 with grid downsampling (S3 T2)`

---

### Task 3: 分区质量诊断模块

**Files:** Create: `composer/zone_diagnostics.py`（纯函数）；Test: `tests/composer/test_zone_diagnostics.py`

- [ ] **Step 1: Write failing test** — 规模分布（面积/建筑数/负荷）、热力站归属一致性（站→zone 归属，每 zone 站数分布）、质心-锚点距离分布（2 km 界值报警）
- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — 纯函数诊断 + JSON 输出
- [ ] **Step 4: Run to verify pass**
- [ ] **Step 5: Commit** — `feat(composer): zone quality diagnostics (S3 T3)`

---

### Task 4: xian 重分区验证

- [ ] **Step 1: 重分区** — xian 全量 54 万点走 **sbatch**（用户 CLAUDE.md 硬约束；降采样 ≤10 万调试可直跑）；时间必填实测记录
- [ ] **Step 2: 诊断报告** — 产出（规模/归属/距离）
- [ ] **Step 3: 回归** — 既有 composer 测试全绿
- [ ] **Step 4: Commit** — `docs(data): xian re-zoning diagnostic report (S3 T4)`
