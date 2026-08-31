# S12 交付物清单（9/15 提交）

> 对齐赛题 §五 提交要求 + §八(二) 命名/报名表规范（`ref/topic/CP-202611…比赛方案.md`）。
> 权威规格：`docs/superpowers/specs/2026-08-05-s12-deliverables-spec.md`（v2）。
> 更新日期：2026-08-08（总体验收审计，Task A；缺口明细见 `docs/deliverables/acceptance-gaps.md`）。
> 清单为"文件名 × 状态 × 负责人"总表，每项附源文档与验收证据。

## 1. 总清单

| # | 文件名（提交物） | 形式 | 状态 | 负责人 | 源文档 / 验收证据 |
|---|------------------|------|------|--------|-------------------|
| 1 | **参赛报名表（盖章扫描件，经系统审核）** | PDF 扫描件 | ⚠️ **风险项**——报名系统开放窗口为 2026-05-30 ~ 06-30（赛题 §八(一)(4)），**已关闭**；须立即与学校确认是否已报名并获系统审核通过，未通过须重新提交 | 队长 / 指导老师 | 挑战杯官网 www.tiaozhanbei.net 申报系统；§八(二) 要求与作品"同步报送" |
| 2 | **作品简介 PPT**（团队介绍 / 场景概述 / 技术路线图） | PPTX（源：markdown） | ✅ 大纲已定（S12 T3）→ 导出待办 | 宣传组（能源 7 中 1 人） | `docs/deliverables/ppt-outline.md`（S12 T3）；答辩深版见 `docs/demo/slide-outline.md` |
| 3 | **详细研究报告 PDF**（五章，≤1 万字） | PDF（源：markdown） | ✅ 已完成（S12 T4） | 数学 3 + 能源 2 | `docs/deliverables/report.md`（S12 T2→T4）；五章大纲见 `docs/deliverables/report-outline.md` |
| 4 | **仿真结果数据表** | XLSX/CSV（源：markdown 表） | ✅ 内容已定（S12 T3） | 能源组 | `docs/deliverables/simulation-tables.md`（S12 T3）；数据锚定各 spec 报告（S1/S5/S8/S9/S10） |
| 5 | **算法源代码包**（标准化结构目录：主程序 / 函数库 / 参数配置分离） | zip/tar（git 归档） | ✅ 结构已核查（S12 T4）；提交日打包 | 技术组长 | 结构核查见 `docs/deliverables/packaging.md`（S12 T4）；仓库即源 |
| 6 | **输入输出数据集及说明**（数据预处理说明 + 字段定义） | 数据目录 + 说明 MD | ✅ 字段定义已定（S12 T3） | 技术组长 | `docs/deliverables/datasets.md`（S12 T3）；`data/derived/README.md`、`data/processed/README.md` |
| 7 | **按 §八(二) 命名打包**（"揭榜挂帅+XX学校+题目名称+参赛者（参赛团队名）"） | 分类压缩包，发 niuweitao97@163.com | 待提交日执行（步骤见 packaging.md） | 队长 | 命名模板与步骤：`docs/deliverables/packaging.md`（S12 T4） |

> 命名要素（§八(二) 原文）："揭榜挂帅+XX学校+题目名称+参赛者（参赛团队名）"。
> 题目名称 = **面向供热格局变革的城镇供热源荷匹配与规划寻优模型构建**（赛题官方题目，§二 原文）。
> 学校 / 团队名占位：**西安建筑科技大学（待队长确认）** / **ThermaNexus（待队长确认）**。

## 2. 报告五章与源文档映射（第 3 项验收证据）

| 章 | 内容 | 源文档 |
|----|------|--------|
| 一 | 负荷预测模型推导 | `docs/derivations/algorithm/25-tft-load-forecasting.md`、`docs/derivations/physics/A1-1r1c-building-model.md`、A2 |
| 二 | 源荷匹配算法逻辑（q± / w_p / SOS2） | `docs/demo/s1-network-restructure-baseline.md`、`thermanexus/optimization/CLAUDE.md`（C1–C18）、`docs/derivations/algorithm/03` |
| 三 | 寻优结果分析（三场景 + Pareto） | `docs/demo/s8-three-scenario-coverage.md`、s6、s7、s9 |
| 四 | 经济性与碳排放评价（S10 财务 + S9 组合） | `docs/demo/s10-economic-depth.md`、`s9-mix-enumeration.md`、`plan-evaluation.md`（L1–L6） |
| 五 | 运行调度优化（MPC + thermasim 闭环） | `docs/derivations/algorithm/27-quantile-aware-mpc.md`、26、09；`docs/demo/s5-oversupply-elimination.md`、`s8-intermittency-adaptation-review.md`、`s11-energy-flow.md` |

## 3. 数字口径纪律（引用时强制遵守）

- **LP objective 单位是元（CNY）**（plan-evaluation 修复了"万元"误读）——所有报告数字按元口径。
- **xian 投资 LP objective 口径演进**（引用必须注明口径与运行日期）：
  428.61 亿（S2 T3，2026-08-05 前，K=12 冬季 288h 链、储热容量决策接入前——报告/PPT/数据表现行
  正文值）→ **481.15 亿**（B2 复算 2026-08-07，含储热容量决策、无夏季时段，b2-legacy-baseline.md）
  → **428.87 亿**（B3 复算 2026-08-08，include_summer_periods=true，典型日链 312h=288 冬+24 夏，
  data/derived/b3_summer_verify_xian-001.json）；**S4 收口后统一复测为最终口径**（O3 联动）。
- **xian 增量财务（O2 ✅，B2）**：改造 481.15 亿 vs do-nothing 529.75 亿；增量 **IRR 15.83%** /
  **静态回收期 6.24 年**（b2-legacy-baseline.md，2026-08-07）——可引用；S10 旧数字（+319.6 亿等）不再引用。
- **S6 储热降本 33.6 亿/年 = 日套利价值口径**（TOU 价差驱动，非跨季价值）；**B3 夏季充储判据为诊断性
  失败**（pit 触底 17.9%，c_rate 0.01 时 8.0% 仍失败——b3-summer-periods.md）——引用时注明。
- 南部两城用 **wuhan 3.36 亿 / chengdu 21.83 亿**（2026-08-07 本地 **ERA5 主路径**复算可复现值，
  注明气象路径与日期；4.77 / 35.98 已废弃）。
- xian 54 zone K=3 3.8min（threads=8）（来源注记：2026-08-07 主 checkout 直跑实测——54 zone K=3、
  threads=8、228.8 s、objective 352.03 亿（K=3 口径），临时脚本未提交、无 git 记录；**S4 收口批次
  运行中（job 3460），待正式网格数据确认**）。
- S5 舒适带命中率：**B4 跨 seed 口径 = 0% ± 0%**（2026-08-08，5 seed，/validate
  window=12h——B3 场景后全面过供热 25.3–31.6°C，见 s5-oversupply-elimination.md §6）；
  24.4%（seed=42）为 B3 前旧口径，不再引用；过供热 **0 小时**（S5 目标，不受影响）；
  **B4 跨 seed 口径验证批次运行中**（回填后更新）。
- xian 全季运行 LP（3648h）不可行（S6 §6：投资定径 vel_cap + C17）——全季运行证据以 virtual-small
  （3625h）/ 南方两城（2569h）承载；引用时注明（O7）。
- 三场景对照：xian 改造 / virtual-small 清洁替代 / wuhan+chengdu 南方新建（s8-three-scenario-coverage §3 口径）。

## 4. 提交前待办（open items）

| # | 事项 | 责任人 | 截止 |
|---|------|--------|------|
| O1 | ~~报名状态确认~~——✅ **已报**（用户确认 2026-08-07） | 队长 | ✅ 8/7 |
| O2 | ~~xian-legacy-001 do-nothing 基线重建~~——✅ **已完成（B2，2026-08-07）**：13 区 + 既有源 22,263.8 MW + existing_first（既有优先 + 最小补缺），增量 IRR 15.83% / 回收期 6.24 年（docs/demo/b2-legacy-baseline.md） | 能源组 | ✅ 8/7 |
| O3 | S4 54/100-zone 网格收口（zone 维度聚合误差回填）——**批次运行中**（SLURM job 3460 s4_calib，任务 2/3 运行、4/5 排队；另有 B4/B6 批次 3551/3552；预计 8/8 深夜–8/9 晨完成）。收口后：回填 K 聚合误差、统一复测 xian 投资口径（§3）、合入 s4-calibration-report.md（分支 worktree-feat-s4-slurm-calibration） | 技术组长 | 9/1 |
| O4 | PPT 导出 + 报告 PDF 排版（pandoc/typora + 图表插入） | 宣传组 | 9/5 |
| O5 | 演示断网演练 + 双显示器彩排（demo-script 排练清单；peak_design_comparison.json 已核验含 410.3/464.2 亿/11.61%） | 答辩组 | 9/10 |
| O6 | 提交日打包（packaging.md 步骤；命名学校/团队名**待队长确认** TODO + 报名表盖章扫描件同步报送） | 队长 | 9/14 |
| O7 | xian 全季运行 LP（3648h）复测/修复（S6 §6 遗留：投资定径 vel_cap + C17 作用域，12/13 区峰值缺口）——修复前报告以 virtual-small 全季验证为运行层证据（诚实注记，见 simulation-tables 注 1） | 技术组长 | 9/1（与 S4 联动） |
