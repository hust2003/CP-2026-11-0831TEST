# 方案评价指标体系（L1-L6）与实测

> 评价算法/规划方案的 L1-L6 分层指标框架——答辩报告引用。判据层为纯函数
> （`thermanexus/analysis/evaluation.py`），编排在 `orchestration/core/
> evaluation.py`（复用 planning 流程函数），CLI 为 `scripts/evaluate_plan.py`。
> 实测：virtual-small-001 全新跑（2026-08-07，K=12）；xian-001 引用既有
> 记录数据（S2/S4/S5/S6/S7/S10 实测，未重跑——完整跑超时注明）。
>
> 图表（生成 2026-08-08，见 `docs/deliverables/figures/README.md`）：
> ![评价体系 L1-L6 结构图](../deliverables/figures/evaluation-l1-l6-framework.png)

## 1. 指标体系定义

| 层 | 指标 | 数据源 | 验收线（判据） |
|----|------|--------|----------------|
| **L1 技术可行性** | 投资/操作 LP status | SolveResult（planning 直通） | optimal → 达标；timeout/infeasible → 警告 |
| | 求解时间 solver_time_s（+墙钟 wall） | SolveResult + 编排计时 | 投资 ≤20s、运行 ≤120s（README 求解规模） |
| | is_local_optimum（SLP 定径信号） | SolveResult（P2-3） | 记录——可行且管成本精确，全局最优性未证明 |
| | Hardy-Cross 后验红绿 | 水力一次后验（S1 T6，需模型+HydraulicInput） | 未实测注明（编排不重复求解）；有报告时全绿 → 达标 |
| **L2 经济性** | objective（年化总成本） | 投资 LP 目标 [CNY]（实证为元口径） | >0 → 达标 |
| | 管径 CAPEX / 泵耗年成本单列 | SolveResult.pipe_capex_CNY / pump_cost_CNY（P2-19） | 记录（None → 警告） |
| | 未年化 CAPEX / 分年 OPEX | SolveResult（S10 T1 财务字段） | 记录 |
| | NPV / IRR / 回收期（新建全量 vs 改造增量） | analysis.economics（S10） | 记录；财务字段缺失 → 警告 |
| **L3 环境性** | 总排放 tCO₂（典型日 + 全季） | 规划侧（典型日）+ 运行 LP supply × 排放因子（全季） | 记录 |
| | 排放强度 tCO₂/MWh | 全季排放 / 全季供能 | ≤0.20 → 达标（文档化默认） |
| | 可再生占比（源组合） | renewable_share（典型日 + 全季） | ≥20% → 达标；≥10% → 警告区 |
| | 边际减排成本 | ε-约束 Pareto（可选） | 未实测注明（默认不跑） |
| **L4 工程合理性** | 能流守恒残差 | S11 extract_energy_flow（操作 LP） | |残差| ≤1e-3 MWh → 达标 |
| | 输配/系统效率 | analysis.energy_flow | 输配 ≥90% → 达标；系统效率记录 |
| | SOC 判据（触底/触顶/日循环/首末偏差） | 投资 LP 典型日链（S6 P2-4） | 触底 ≤5%、触顶 ≤5%、日循环 ≤2/天、首末 ≤10% |
| | 管径分布多样性 | 场景管网 PipeDef.diameter_mm | 记录（档数/占比/变异系数） |
| **L5 动态运行质量** | 舒适带命中率 / 超限时长 / 最大偏差 | /validate 闭环实测（S5 校验带 24/18°C） | 命中率 ≥95% → 达标；≥80% 警告区（可选 flag，900s 预算） |
| **L6 口径/聚合** | K 聚合误差 | 多 K 投资 LP（S4 口径：参照 = 最大 K） | |误差| ≤5% → 达标（可选 flag） |
| | 粒度敏感度 | 不同 zone 数（S4 报告） | 注明（不同 zone = 不同网络拓扑，非聚合误差） |

**判据契约**：每指标条目 = `{"value", "criterion": {"level", "passed",
"reason"}}`；`level` ∈ **pass（达标）/ warn（警告）/ record（记录性，
含 not_measured 注明）**。验收线为模块级常量（`analysis/evaluation.py`），
文档化可覆盖。virtual-small 全量实测 87 条指标：**29 达标 / 19 警告 /
39 记录**。

## 2. 架构

```
scripts/evaluate_plan.py        ← CLI 薄壳（输出 Markdown + JSON）
        ↓
orchestration/core/evaluation.py ← 评价编排（零 HTTP）——复用 planning 流程函数
        ↓  run_full_optimize_pipeline（投资 LP，K 默认 12）
        ↓  run_operation_pipeline（操作 LP，投资 optimal 时）
thermanexus/analysis/evaluation.py ← 指标纯函数（零 Pyomo）——判据层
```

- **默认路径**：pipeline → 投资 LP → 操作 LP → L1/L2/L3/L4 全算。
- **可选 flag**：`--with-closed-loop`（L5 实测，`closed_loop_timeout_s`
  默认 900s = 15min，超时标记 not_measured）、`--with-k-sweep`（L6 多 K
  扫描，默认档位 3/6/9）。
- **改造增量口径**：自动解析 `{city}-legacy-001` 兄弟基线并复用
  `run_financial_analysis_pipeline`；新建场景仅全量口径（注明）。
- **本次一并修复**：LP objective 单位实证为 **元（CNY）**（xian 4.2861e10 ≈
  428.61 亿、virtual-small 1.34e9 ≈ 13.4 亿，与 S4/S8 报告交叉验证）——
  `planning._build_result_dict` 原按"万元"×1e4 使 LCOH/成本分解整体放大
  1e4，已修正；`OptimizePipelineResult` 新增 `is_local_optimum` 字段。

## 3. virtual-small-001 实测（2026-08-07，全新跑）

配置：K=12（= 场景默认）、操作 LP optimal、K 扫描 3/6/9。耗时：投资 LP
24.9s solver（墙钟 25.8s）+ 操作 LP 57.0s solver（墙钟 91.4s）。

| 层 | 指标 | 实测值 | 判据 |
|----|------|--------|------|
| L1 | 投资 LP status | optimal | ✅ |
| | 投资求解时间 | 24.9s（>20s 预算） | ⚠️ |
| | is_local_optimum | 是（SLP 定径路径） | 📝 |
| | 操作 LP status / 时间 | optimal / 57.0s（≤120s） | ✅ |
| | Hardy-Cross 后验 | 未实测（需模型 + HydraulicInput） | 📝 |
| L2 | 年化总成本 objective | **13.39 亿元**（1,338,588,239 CNY） | ✅ |
| | 管径 CAPEX / 泵耗年成本 | 129.2 万 / 403.9 万 CNY | 📝 |
| | 未年化 CAPEX / 分年 OPEX | 59.86 亿 / 9.28 亿 CNY/年 | 📝 |
| | NPV（30y @5%，全量口径） | −202.5 亿 CNY | 📝 |
| | IRR / 回收期 | None（纯成本流——全量口径常态） | 📝 |
| | LCOH | 4002 CNY/MWh（**典型日口径**——planning 既有实现，分母为典型日聚合供热，非全季；答辩引用需注明） | 📝 |
| L3 | 总排放（典型日 / 全季） | 111,861 / **1,387,631 tCO₂** | 📝 |
| | 排放强度 | 0.336 tCO₂/MWh（>0.20） | ⚠️ |
| | 可再生占比（典型日 / 全季） | 0.0% / 0.0%（LP 未选中可再生源——经济性排序，非机制失效） | ⚠️ |
| | 边际减排成本 | 未实测（需 ε-约束 Pareto） | 📝 |
| L4 | 能流守恒残差 | −0.0 MWh（balanced ✓） | ✅ |
| | 输配效率 / 系统效率 | 99.96% / 98.29% | ✅ / 📝 |
| | 管损率 / 泵耗电热比 | 0.042% / 0.055% | 📝 |
| | SOC（water_tank，投资典型日链） | 触底 43–49%（✗）、触顶 6–10%（✗）、日循环 0.92–0.94（✓）、首末偏差 0.16%（✓） | ⚠️ |
| | SOC（pit_storage） | 触底 7–13%（✗）、触顶 23–34%（✗）、日循环 0.16–0.26（✓）、首末 0.03%（✓） | ⚠️ |
| | 管径多样性 | 6 段 / 2 档（1000/1200 mm），占比 0.333，CV 0.083 | 📝 |
| L5 | 舒适带指标 | 未实测（闭环默认关闭——`--with-closed-loop` 启用；xian 历史实测见下表） | 📝 |
| L6 | K 聚合误差（参照 K=12） | k3 **−2.66%**、k6 −0.70%、k9 +1.26%；最大 **2.66%** ≤5% | ✅ |

**SOC 判据解读**（与 S6 报告同构）：触底/触顶超验收线捕获"供热季窗口内
无夏季充储代表时段 → 跨季储热退化为日间套利"的建模缺口——判据设计目的
就是防止叙事失真（S6 §3 结构解读）；日循环与首末偏差均达标。

## 4. xian-001 实测（引用既有记录，未重跑）

> xian 完整评价（投资 LP ~250s + 全季操作 LP 数分钟）超本报告时间预算，
> 列示既有实测记录（来源注明）；答辩引用时注明口径与日期。

| 层 | 指标 | 记录值 | 来源 |
|----|------|--------|------|
| L1 | 投资 LP 248s / optimal（K=12，IPM） | 248s / 428.61 亿 | S2 T3 实测 |
| | is_local_optimum | 是（SLP 定径，2-3 轮收敛） | S4 §6 |
| L2 | 目标 428.61 亿元；管网 CAPEX 0.482 亿（0.11%）、泵耗 1.766 亿（0.41%） | K=9 档 | S4 §4 |
| | 未年化 CAPEX / 分年 OPEX | 1,858.7 亿 / 294.5 亿 CNY/年 | S10 |
| | 增量 NPV（30y @5%） | **+319.6 亿 CNY**（CF0 +2.67 亿、年省 +20.6 亿） | S10 |
| | 增量回收期 / IRR | 0 / 无定义——**口径退化信号**（do-nothing 基线不忠实，S10 挂 note） | S10 |
| L3 | 排放（成本端 ε 点） | 42,716,037 tCO₂（成本端）；减排端 18,787,220 tCO₂ | S7 Pareto |
| | 可再生占比 | 0 MW 风电（默认参数所有 ε 点）——经济性原因 | S7 |
| | 边际减排成本 | ≈4,400 CNY/tCO₂（650 MW 风电情景，S7 远期成本） | S7 |
| L4 | SOC（投资 LP 典型日链） | 触底 45.5%（✗）、触顶 16.0%（✗）、首末 0.09%（✓）、日循环 1.96（✓） | S6 |
| | 管径多样性 | 13-zone 管网（档数未单列——S4 网格数据可补） | S4 |
| L5 | 舒适带（seed=42 复测） | 命中率 24.4%（38/156）、过供 0h、欠供 118h、最大欠供 3.63°C | S5 |
| L6 | K 聚合误差（参照 K=9） | k3 −1.96%、k5 +0.45%、k9 +0.00%（推荐 K=3/9） | S4 |

## 5. CLI 用法

```bash
uv run python scripts/evaluate_plan.py virtual-small-001                 # 默认路径（L1-L4）
uv run python scripts/evaluate_plan.py virtual-small-001 --with-k-sweep  # + L6 多 K 扫描
uv run python scripts/evaluate_plan.py xian-001 --with-closed-loop --closed-loop-timeout 900
# 输出：data/derived/{id}/evaluation_{id}.json（机器可读）+ docs/demo/evaluation_{id}.md（指标表）
# 覆盖输出路径：--json-out / --md-out
```

## 6. 已知问题与标注

1. **LCOH 为典型日口径**（planning 既有实现，分母 = 典型日聚合供热非全季）——答辩引用需换算或标注。
2. **Hardy-Cross 后验**未纳入默认路径（需求解后模型 + HydraulicInput，S1 T6 降级为一次后验）——纯函数已支持报告输入，编排按 not_measured 注明。
3. **L5 闭环**默认关闭（时间预算）；实测结果对气象随机游走种子敏感（S5 遗留：seed=42 固定后测量可复现，未播种样本不可复现）。
4. **xian 完整评价**未重跑（投资 ~250s + 全季操作 LP 超预算）——上表为既有记录汇总；需完整跑时用 `sbatch` 提交（本机 SLURM 纪律）。
5. **virtual-small 可再生占比 0.0%** 为 LP 经济性排序结果（煤/气源更便宜），非机制问题——S7 已证明风电接入机制有效（低成本情景下 650 MW 风电入选）。
6. 判据阈值（排放强度 0.20 tCO₂/MWh、可再生 20%、输配 90% 等）为**文档化默认**，模块常量可覆盖——答辩引用时以本表验收线为准。
