# S1 网络重构求解基线记录

> 对齐：spec v2 §5 验收 5（`docs/superpowers/specs/2026-08-05-s1-pipe-flow-optimization-spec.md`）+
> DECISIONS.md D57 重评估锚。本文档是 **P2-8 基线修正**与 **P2-9 D57 重评估锚**的唯一记录载体。
> 数据来源：分支实测（T4–T7 commit 报告值 + `data/derived/s1_four_city_regression.json`，gitignored
> 派生产物，由 `scripts/regression_s1_four_city.py` 生成）。
> 记录日期：2026-08-06（S1 T8）。

## 1. 求解时间基线

### xian 投资 LP：重构前 vs 重构后

| 口径 | 求解时间 | objective | 备注 |
|---|---|---|---|
| 重构前（C14 后口径，8/4 夜实测，demo-script 记录） | **341.8s** | **436.4 亿** | 165k 变量 / 185k 约束，HiGHS 单纯形 284k 迭代，threads 无关；取代 8/4 白天"35.5s / 461.9 亿"（C14 级联修复 e08eb1b 后口径，见 `docs/demo/demo-script.md` 实测基准） |
| 重构后（含 SOS2 定径不动点 SLP） | **待 T7 回归后补** | 待 T7 补 | 跑 `uv run python scripts/regression_s1_four_city.py --city xian-001`，结果落 `data/derived/s1_four_city_regression.json` |

### virtual-small 投资 LP（重构后三条路径）

| 路径 | 求解时间 | 备注 |
|---|---|---|
| 纯 LP 基线（重构前） | ~20s | spec §3.3 记录 |
| 精确 SOS2 MIP（HiGHS） | 600s 无法收敛 | 根松弛 LP ~26s/节点 + 凹成本端点弦结构 gap ~14% 无法用割收紧；appsi_highs 与 legacy 均 `NotImplementedError`（Pyomo 6.10.1） |
| 定径不动点（SLP，T4 实测） | **~41s** | T4 commit 5681b68/080e95b 记录；2-3 轮收敛 |
| 定径不动点（T7 回归复测，8/6） | **30.5s solver / 31.1s wall** | `s1_four_city_regression.json`：status=optimal、w_p 全部有限、6 管、w_p_max=148.7 MW、checks_pass=true |

## 2. objective 值

- **virtual-small 重构后（T4/T7 实测）**：**1.302e9**（1,302,210,747.5，投资 LP，optimal，is_local_optimum=true）
- **xian**：待 T7 补（占位见 §7）

## 3. D57 重评估锚（P2-9）

**重评估规则**：xian 重构后 objective vs **436.4 亿**（C14 后口径）偏差 >5% 须出复核说明
（|objective_post − 43.64e9| / 43.64e9 > 5%）。

**xian 数据未出（待 T7）**。偏差构成预判：

- **436.4 亿不含管网 CAPEX**——重构前成本模型无管道管径项（一次管网造价不在 LP 目标中，
  见 `data/derived/README.md` 技术债 backlog #1）
- **重构后目标含**：管径 CAPEX（SOS2 年化表）+ 泵耗单列项（`pipe_capex_CNY` / `pump_cost_CNY`）
  ——这两项即新口径相对 436.4 亿的**新增构成**，偏差主来源
- 量级参考：virtual-small 中两项合计占目标 ~0.4%（§4）——xian 预期同量级，但偏差仍须
  显式复核并按构成解释，不凭量级豁免

> 复核说明应包含：口径对照表（436.4 亿不含管网 CAPEX vs 重构后含管径 CAPEX + 泵耗）、
> 各构成项数值、SLP 本地最优声明（0.4% 二阶项不影响 5% 阈值判定）。

## 4. 成本构成（virtual-small E2E，T5/T7 实测）

投资 LP 单列成本字段（OptimizeResult.pipe_capex_CNY / pump_cost_CNY，T5 P2-19）：

| 项 | 值 | 占目标（1.302e9） |
|---|---|---|
| pipe_capex_CNY | **1.26e6**（1,263,228） | 0.097% |
| pump_cost_CNY（年化） | **3.77e6**（3,768,534） | 0.29% |
| 合计 | ~5.03e6 | **~0.39%** |

- **泵耗 ≈ 3× 管 CAPEX**（3.77e6 / 1.26e6 ≈ 2.98）——设计意图成立（管径 CAPEX 入目标后，
  泵耗作为运行侧同向项，量级关系符合预期）
- 与 spec §3.3 声明的"管成本占目标 ~0.4%"一致
- 语义：无管段 / 无造价表 / 非 optimal → None（既有消费者零破坏）

## 5. 口径变化声明（T6 交接）

- **/hydraulic 流量口径**：t0 快照 → **设计工况峰值吞吐**（全时序 q⁺+q⁻ 的峰值，逐管索引 P
  对齐）。理由：t0 快照无意义（投资 LP 跨区流峰值在极寒小时，见 T4 对向流正则后 q⁺/q⁻ 互斥）。
  **报告流速按峰值校核——更严**（`_extract_pipe_flows` docstring，orchestration/api/routes/hydraulic.py）
- **stream 60s timeout 对 xian 的边界**：`/hydraulic/stream` 单帧 NDJSON，`solver_timeout_s`
  默认 **60s**（120s 过渡值随反馈环删除收敛回 60s，T6）——xian 投资 LP 341.8s ≫ 60s，
  **xian 不走 stream**；xian 用非 stream `/hydraulic`（`solver_timeout_s` 默认 **600s**，
  schemas.py HydraulicRequest）一次后验

## 6. 遗留与风险

1. **SLP 本地最优声明**：定径不动点仅本地最优（`SolveResult.is_local_optimum=true`）；管径+泵耗
   占目标 ~0.4%（二阶量级），P2-9 的 5% 重评估阈值不受影响；S4（SLURM 标定）引入原生 SOS2
   求解器（CBC/SCIP）可回退精确路径复核偏差
2. **两阶段峰值前提**：运行 LP 的 P_new 硬 vel_cap 按投资定径管径——可行性依赖
   **"全时序 op 峰值 ≤ 投资典型日峰值"**前提（典型日切片漏真实峰值时 `/operation` 硬
   infeasible，`/validate` 有基线回退而 `/operation` 没有）。运维建议：op infeasible 时以
   场景管径重试（不传 `pipe_diameter_mm` 回宽松 vel_cap，spec P2-1 守卫 + 告警日志）
3. **contracts.hydraulic_penalty_base_CNY 历史字段保留**：反馈环与罚项已删（T6），该字段
   docstring 标注历史遗留、不再生效（M3）；场景 JSON 零字段变更保持兼容，不删除以维持旧
   场景可读

## 7. 待补数据清单（T7 回归完成后填入）

| # | 项 | 填入位置 |
|---|---|---|
| 1 | xian 重构后投资 LP 求解时间（solver/wall） | §1 xian 重构后行 |
| 2 | xian 重构后 objective | §2 xian 行 |
| 3 | xian pipe_capex_CNY / pump_cost_CNY（+ 占比） | §4 追加 xian 行 |
| 4 | xian objective vs 436.4 亿偏差（>5% 出复核说明） | §3 偏差实算与复核说明链接 |
