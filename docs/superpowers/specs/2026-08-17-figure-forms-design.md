# 图型改进设计：论文终稿对比类条形图 → 哑铃/棒棒糖/坡图

> 2026-08-17 · 用户指令：论文终稿（reports/260816/论文终稿.md）部分条形图形式不佳，改图型+配色一并优化。范围经确认：对比类 5 张在文图。

## 1. 背景与范围

- 论文 `reports/260816/论文终稿.md` 引用 24 张图，其中 8 张为 `geom_col` 条形图；用户选定其中**对比类 5 张**做形式替换，图型+配色一起优化。
- 生成脚本：`reports/260816/make_report_figures.R`（conda r-env，单一可复算源，数据全部来自 `data/derived/` JSON）。
- 不改动的图：lcoh / k_accuracy / capacity_mix / tornado（规范形式保留）；未引用图（fig_mpc_status、fig_grade_matching）不动。

## 2. 逐图设计

### 2.1 fig_baseline_gaps（§5.6）→ 水平哑铃图
- y 轴三档，x 轴 gap %，0 处竖虚线；每档 cost（蓝 `#1f77b4`）与 emission（红 `#d62728`）两圆点细线相连，点旁标注数值（含正负号）。
- 图例说明 "positive = LP better"。
- 数据：cost_gap_pct / emission_gap_pct（north −1.07/+3.22、smallcity +10.65/+89.64、south +10.18/−0.22）。

### 2.2 fig_mpc_before_after（§7.2）→ 水平哑铃图 + log10 轴
- x 轴 violations（log10，跨度 77–1819），y 轴四城；before（灰 `#9e9e9e`）→ after（蓝 `#1f77b4`）圆点连线。
- north 修复前不可行：无数据点，左端红色 × 记号 + "infeasible (step-9)" 标注。
- 数据：before/after = NA/77、105/85、162/143、1819/1599（同现有硬编码）。

### 2.3 fig_exergy（§5.5）→ 上哑铃 + 下棒棒糖
- 上板：三档 ON（蓝 `#1f77b4`）/OFF（橙 `#ff7f0e`）圆点相连（η_ex 0.7548 vs 0.7536 等，两点几乎重合），附 "ON ≈ OFF" 标注，图题强调级联代价≈0。
- 下板：成本增量（0.45/1.04/0.85%）改垂直棒棒糖（0 基线杆 + 圆点 + 数值）。

### 2.4 fig_financial（§6.2）→ 三面板（patchwork 横排）
- 面板 A：CAPEX 三档棒棒糖（23.11/11.42/19.56 亿元）。
- 面板 B：OPEX 哑铃——do-nothing（灰）vs retrofit（蓝）每档两点相连。
- 面板 C：排放强度哑铃——do-nothing vs retrofit 每档两点相连；south do-nothing 无参照 → 单点 + "n/a (no existing sources)" 标注。
- 数据：financial_{tier}/result.json（现有读取逻辑不变）。

### 2.5 fig_north_waste（§6.3）→ 坡图（slope chart）
- 3 小面板（运行成本 / 储热放热 / 余热占比），x 轴两场景（baseline → 变体），连线 + 端点圆点；线上标注 −37%、0→56.9 GWh、0→21.3%。
- 配色：baseline 灰 `#9e9e9e`，变体绿 `#2ca02c`。

## 3. 配色与主题

- 对比对语义色（before/ON/do-nothing/baseline = `#9e9e9e`；after/OFF/retrofit/variant = `#1f77b4`，north_waste 变体 = `#2ca02c`；cost/emission = `#1f77b4` vs `#d62728`）。
- 档位色（`#1f77b4`/`#ff7f0e`/`#2ca02c`）不变。
- `theme_report` 微调：分类轴仅水平网格线、坐标标签字号统一、图例置顶。

## 4. 实现约束

- 只改 `make_report_figures.R` §5/§6/§16/§17/§18 五段；哑铃图用原生 `geom_segment + geom_point`，**不引入 ggalt 等新依赖**。
- 数据源不变（同 JSON）；其他 19 张图代码不动。
- 文件名不变（fig_baseline_gaps / fig_exergy / fig_mpc_before_after / fig_financial / fig_north_waste），论文图引用路径不变，正文无需改引用。
- 重跑命令：`conda run -n r-env Rscript make_report_figures.R`（cwd = reports/260816/）。

## 5. 验证

1. 重跑无报错，24 张 PNG 全部写出（R 脚本输出 "ALL FIGURES DONE"）。
2. 论文/报告图引用路径仍有效（文件名未变）。
3. 用户目检 5 张新图效果（本环境无法读图，目检由用户执行）。
