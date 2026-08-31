# 图型改进实施计划：论文对比类 5 图 → 哑铃/棒棒糖/坡图

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 `reports/260816/make_report_figures.R` 中 5 张对比类条形图（baseline_gaps / exergy / mpc_before_after / financial / north_waste）改为语义更贴合的哑铃图/棒棒糖图/坡图，配色一并优化，重跑图集。

**Architecture:** 只改 R 脚本五段（§5/§6/§16/§17/§18），数据源 JSON 不变，文件名不变（论文图引用路径不受影响）。哑铃图用 ggplot2 原生 `geom_segment + geom_point` 实现，不引入 ggalt。验证方式：脚本重跑 + PNG 写出 + 用户目检（本环境无法读图，以脚本输出与文件状态为客观验证）。

**Tech Stack:** R 4.5.3 (conda r-env) + ggplot2/dplyr/tidyr/patchwork/scales/viridis；脚本运行：`conda run -n r-env Rscript make_report_figures.R`（cwd = `reports/260816/`）。

---

## 执行前置说明

- **直接在 main 执行，不用 worktree**：R 脚本读取 `data/derived/`（gitignored，物理存在于 main checkout）；worktree 不含 gitignored 文件，图集无法生成。
- **cwd 陷阱**：shell 每次命令后重置到上次 cd 处——每条命令用绝对路径或先 `cd /home/ZWZ/ZWZ/CP-202611/reports/260816`。
- **PNG 均为 gitignored**（git 只跟踪 R 脚本）：每任务验证只检查 PNG 写出与 mtime，commit 只提交 `make_report_figures.R`。
- **无单元测试框架**：本任务产物是 ggplot 对象渲染出的 PNG，"测试"即渲染成功 + 文件写出；每个任务的重跑会生成全部 24 张图（耗时秒级），只检查目标图 mtime 即可。
- **版本 bump**：图集管线变更非产品功能，不 bump 版本（如需 bump 由用户另行指示）。

## 数据前置（已核实，勿重复探查）

- financial JSON：south 档 `do_nothing.emission_tco2 = 0.0`、`served_heat_mwh = 0.0` → 原代码 `intens_dn` 得 NaN，需转 NA 并加 "n/a" 标注（Task 4）。
- 现有 R 脚本变量（上游不变）：`gap_long`（tier/metric/gap_pct）、`ex_long`（tier/mode/eta）、`ex`（tier/cost_inc）、`mpc_ba_long`（city/run/viol）、`fin`（tier/capex/opex_new/opex_dn/intens_new/intens_dn）、`nw_cmp`（scenario factor/op_cost_bn/storage_out_gwh/waste_share_pct）、`TIER_COL_LAB`、`theme_report()`、`save_png()`。

---

### Task 1: fig_baseline_gaps 改水平哑铃图

**Files:**
- Modify: `reports/260816/make_report_figures.R` §5（`# 5. P1-3 基准差` 段落，现 p5 为分组柱）

- [ ] **Step 1: 替换 p5 代码块**

用 Edit 工具将 §5 中从 `p5 <- ggplot(gap_long, ...` 到 `save_png(p5, "fig_baseline_gaps.png")` 的整段替换为：

```r
p5 <- ggplot(gap_long, aes(gap_pct, tier, color = metric)) +
  geom_line(aes(group = tier), linewidth = 0.5, alpha = 0.5) +
  geom_point(size = 3.4) +
  geom_vline(xintercept = 0, linetype = "dashed", color = "grey40", linewidth = 0.5) +
  geom_text(aes(label = sprintf("%+.2f%%", gap_pct)),
            hjust = ifelse(gap_long$gap_pct >= 0, -0.5, 1.5), size = 3.2) +
  scale_x_continuous(expand = expansion(mult = c(0.12, 0.25))) +
  scale_color_manual(values = c(cost = "#1f77b4", emission = "#d62728"),
                     labels = c(cost = "Cost gap (LP better)", emission = "Emission gap (LP cleaner)")) +
  labs(y = NULL, x = "Gap vs merit-order baseline [%]",
       title = "LP vs persistence/merit-order baseline: cost & emission gaps (positive = LP better)",
       color = NULL) + theme_report()
save_png(p5, "fig_baseline_gaps.png")
```

同时将 §5 节注释头 `# 5. P1-3 基准差（分组柱状 + 零线）` 改为 `# 5. P1-3 基准差（水平哑铃：±值 + 零线）`。

- [ ] **Step 2: 重跑并验证**

Run: `cd /home/ZWZ/ZWZ/CP-202611/reports/260816 && conda run -n r-env Rscript make_report_figures.R`
Expected: 末尾输出 `ALL FIGURES DONE`，无 error 栈；随后 `ls -la figures/fig_baseline_gaps.png` 显示 mtime 为刚刚、大小 > 30KB。

- [ ] **Step 3: Commit**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git add reports/260816/make_report_figures.R
git commit -m "feat(report): fig_baseline_gaps 分组柱改水平哑铃图（±值 + 零线语义强化）"
```

---

### Task 2: fig_exergy 改上哑铃 + 下棒棒糖

**Files:**
- Modify: `reports/260816/make_report_figures.R` §6（`# 6. P1-4 能质匹配` 段落，现 ea/eb 为分组柱）

- [ ] **Step 1: 替换 ea/eb 代码块**

将 §6 中从 `ea <- ggplot(ex_long, ...` 到 `save_png(p6, "fig_exergy.png", w = 10, h = 7.5)` 的整段替换为：

```r
ea <- ggplot(ex_long, aes(eta, tier, color = mode)) +
  geom_line(aes(group = tier), linewidth = 0.5, alpha = 0.5) +
  geom_point(size = 3.4) +
  geom_text(aes(label = sprintf("%.4f", eta)), hjust = -0.35, size = 3.2) +
  scale_x_continuous(limits = c(NA, 1.06)) +
  annotate("text", x = 1.04, y = 2.5, label = "ON ≈ OFF", size = 3.2,
           color = "grey30", hjust = 0) +
  scale_color_manual(values = c(eta_on = "#1f77b4", eta_off = "#ff7f0e"),
                     labels = c(eta_on = "Cascade ON", eta_off = "Cascade OFF")) +
  labs(y = NULL, x = "Exergy efficiency",
       title = "Exergy efficiency: C14 cascade ON vs OFF (nearly coincident → cascade cost ≈ 0)",
       color = NULL) + theme_report()
eb <- ggplot(ex, aes(tier, cost_inc, color = tier)) +
  geom_segment(aes(x = tier, xend = tier, y = 0, yend = cost_inc),
               linewidth = 0.5, color = "grey60") +
  geom_point(size = 3.4) +
  geom_text(aes(label = sprintf("%.2f%%", cost_inc)), vjust = -0.6, size = 3.4) +
  scale_color_manual(values = TIER_COL_LAB, guide = "none") +
  labs(x = NULL, y = "Cost increase [%]",
       title = "Investment cost increase with cascade constraint") +
  theme_report() + theme(axis.text.x = element_text(angle = 12, hjust = 1))
p6 <- ea / eb + plot_layout(heights = c(3, 2))
save_png(p6, "fig_exergy.png", w = 10, h = 7.5)
```

- [ ] **Step 2: 重跑并验证**

Run: `cd /home/ZWZ/ZWZ/CP-202611/reports/260816 && conda run -n r-env Rscript make_report_figures.R`
Expected: `ALL FIGURES DONE`，`figures/fig_exergy.png` mtime 更新、大小 > 50KB。

- [ ] **Step 3: Commit**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git add reports/260816/make_report_figures.R
git commit -m "feat(report): fig_exergy 上板改哑铃（ON≈OFF 可视化）、下板改棒棒糖"
```

---

### Task 3: fig_mpc_before_after 改水平哑铃 + log10 轴

**Files:**
- Modify: `reports/260816/make_report_figures.R` §16（`# 16. MPC 修复前后对比` 段落，现 p16 为分组柱）

- [ ] **Step 1: 替换 p16 代码块**

将 §16 中从 `p16 <- ggplot(mpc_ba_long, ...` 到 `save_png(p16, "fig_mpc_before_after.png")` 的整段替换为（`mpc_ba` 数据框与 `pivot_longer` 行不动）：

```r
p16 <- ggplot(mpc_ba_long, aes(viol, city, color = run)) +
  geom_line(aes(group = city), linewidth = 0.5, alpha = 0.5, na.rm = TRUE) +
  geom_point(size = 3.4, na.rm = TRUE) +
  annotate("point", x = 50, y = 1, shape = 4, color = "red", size = 6) +
  annotate("text", x = 32, y = 1, label = "infeasible (step-9)", color = "red",
           size = 3.0, hjust = 1) +
  geom_text(aes(label = ifelse(is.na(viol), NA_character_, sprintf("%d", viol))),
            hjust = -0.5, size = 3.2, na.rm = TRUE) +
  scale_x_log10(labels = comma, expand = expansion(mult = c(0.12, 0.25))) +
  scale_color_manual(values = c(before = "#9e9e9e", after = "#1f77b4"),
                     labels = c(before = "Before fix (00ef31c)", after = "After fix")) +
  labs(y = NULL, x = "Comfort violations [zone-hours] (48h window, log scale)",
       title = "MPC closed-loop 48h: comfort violations before vs after physics fix (north now feasible)",
       color = NULL) + theme_report()
save_png(p16, "fig_mpc_before_after.png")
```

- [ ] **Step 2: 重跑并验证**

Run: `cd /home/ZWZ/ZWZ/CP-202611/reports/260816 && conda run -n r-env Rscript make_report_figures.R`
Expected: `ALL FIGURES DONE`，`figures/fig_mpc_before_after.png` mtime 更新、大小 > 30KB。

- [ ] **Step 3: Commit**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git add reports/260816/make_report_figures.R
git commit -m "feat(report): fig_mpc_before_after 改水平哑铃 + log10（1599→77 降幅可视化，north 不可行标注）"
```

---

### Task 4: fig_financial 改三面板（CAPEX 棒棒糖 + OPEX/强度哑铃）

**Files:**
- Modify: `reports/260816/make_report_figures.R` §17（`# 17. B2 增量财务` 段落，现 p17a/p17b 为分组柱）

- [ ] **Step 1: 替换 p17a/p17b 代码块**

将 §17 中从 `fin_long <- fin %>% select(tier, capex, opex_new, opex_dn) %>%` 到 `save_png(p17, "fig_financial.png", w = 10, h = 7.5)` 的整段替换为：

```r
fin <- fin %>% mutate(intens_dn = ifelse(is.finite(intens_dn), intens_dn, NA))
fin_long <- fin %>% select(tier, capex, opex_new, opex_dn) %>%
  pivot_longer(-tier, names_to = "metric", values_to = "bn")
finA <- ggplot(fin, aes(tier, capex)) +
  geom_segment(aes(x = tier, xend = tier, y = 0, yend = capex),
               linewidth = 0.5, color = "grey60") +
  geom_point(size = 3.4, color = "#d62728") +
  geom_text(aes(label = sprintf("%.2f", capex)), vjust = -0.6, size = 3.0) +
  labs(x = NULL, y = "100M CNY", title = "Retrofit CAPEX") + theme_report()
finB <- ggplot(fin_long, aes(bn, tier, color = metric)) +
  geom_line(aes(group = tier), linewidth = 0.5, alpha = 0.5) +
  geom_point(size = 3.2) +
  geom_text(aes(label = sprintf("%.2f", bn)), hjust = -0.5, size = 3.0) +
  scale_x_continuous(expand = expansion(mult = c(0.05, 0.25))) +
  scale_color_manual(values = c(opex_new = "#1f77b4", opex_dn = "#9e9e9e"),
                     labels = c(opex_new = "Retrofit OPEX/yr", opex_dn = "do-nothing OPEX/yr")) +
  labs(y = NULL, x = "100M CNY / yr", title = "Annual OPEX", color = NULL) + theme_report()
fin2 <- fin %>% select(tier, intens_new, intens_dn) %>%
  pivot_longer(-tier, names_to = "metric", values_to = "intens")
finC <- ggplot(fin2, aes(intens, tier, color = metric)) +
  geom_line(aes(group = tier), linewidth = 0.5, alpha = 0.5, na.rm = TRUE) +
  geom_point(size = 3.2, na.rm = TRUE) +
  annotate("text", x = 0.34, y = 3, label = "n/a (no existing sources)",
           size = 2.8, color = "grey40", hjust = 1) +
  geom_text(aes(label = ifelse(is.na(intens), NA_character_, sprintf("%.3f", intens))),
            hjust = -0.5, size = 3.0, na.rm = TRUE) +
  scale_x_continuous(limits = c(0, 0.46)) +
  scale_color_manual(values = c(intens_new = "#1f77b4", intens_dn = "#9e9e9e"),
                     labels = c(intens_new = "Retrofit", intens_dn = "do-nothing")) +
  labs(y = NULL, x = "tCO2/MWh", title = "Emission intensity (equal-heat basis)",
       color = NULL) + theme_report()
p17 <- finA | finB | finC
save_png(p17, "fig_financial.png", w = 13, h = 4.5)
```

- [ ] **Step 2: 重跑并验证**

Run: `cd /home/ZWZ/ZWZ/CP-202611/reports/260816 && conda run -n r-env Rscript make_report_figures.R`
Expected: `ALL FIGURES DONE`，`figures/fig_financial.png` mtime 更新、大小 > 40KB。

- [ ] **Step 3: Commit**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git add reports/260816/make_report_figures.R
git commit -m "feat(report): fig_financial 三面板——CAPEX 棒棒糖 + OPEX/排放强度哑铃（south dn 为 0/0 NaN 转 NA 标注）"
```

---

### Task 5: fig_north_waste 改坡图（slope chart）

**Files:**
- Modify: `reports/260816/make_report_figures.R` §18（`# 18. north vs north-waste` 段落，现 p18 为 3 面板柱图）

- [ ] **Step 1: 替换 p18 代码块**

将 §18 中从 `nw_long <- nw_cmp %>% pivot_longer(-scenario, names_to = "metric", values_to = "value")` 到 `save_png(p18, "fig_north_waste.png", w = 9.5, h = 8)` 的整段替换为：

```r
nw_long <- nw_cmp %>% pivot_longer(-scenario, names_to = "metric", values_to = "value")
nw_long$step <- as.numeric(nw_long$scenario)
p18 <- ggplot(nw_long, aes(step, value, group = metric, color = scenario)) +
  geom_line(linewidth = 0.9) + geom_point(size = 3.2) +
  geom_text(aes(label = sprintf("%.2f", value)), vjust = -0.7, size = 3.0) +
  facet_wrap(~metric, ncol = 3, scales = "free_y",
             labeller = labeller(metric = c(op_cost_bn = "Operation cost [100M CNY]",
                                            storage_out_gwh = "Storage discharge [GWh]",
                                            waste_share_pct = "Waste-heat supply share [%]"))) +
  scale_x_continuous(breaks = 1:2, labels = c("Baseline", "+waste heat\n+seasonal storage")) +
  scale_color_manual(values = c(`North (baseline)` = "#9e9e9e",
                                `North + waste heat/seasonal storage` = "#2ca02c"),
                     guide = "none") +
  labs(x = NULL, y = NULL,
       title = "North tier: waste heat + seasonal storage variant vs baseline (operation LP, K=12)") +
  theme_report() + theme(axis.text.x = element_text(size = 8),
                         panel.spacing = unit(0.8, "lines"))
save_png(p18, "fig_north_waste.png", w = 11, h = 3.8)
```

- [ ] **Step 2: 重跑并验证**

Run: `cd /home/ZWZ/ZWZ/CP-202611/reports/260816 && conda run -n r-env Rscript make_report_figures.R`
Expected: `ALL FIGURES DONE`，`figures/fig_north_waste.png` mtime 更新、大小 > 30KB。

- [ ] **Step 3: Commit**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git add reports/260816/make_report_figures.R
git commit -m "feat(report): fig_north_waste 改坡图（baseline→变体方向可视化）"
```

---

### Task 6: 全量重跑 + 完整性校验

**Files:**
- Verify: `reports/260816/figures/*.png`（24 张）、`reports/260816/论文终稿.md`（图引用路径）

- [ ] **Step 1: 全量重跑**

Run: `cd /home/ZWZ/ZWZ/CP-202611/reports/260816 && conda run -n r-env Rscript make_report_figures.R 2>&1 | tail -5`
Expected: 最后一行 `ALL FIGURES DONE`；`grep -c "^wrote"` 计数 ≥ 24。

- [ ] **Step 2: 校验 24 张 PNG 均为本次生成**

Run:
```bash
cd /home/ZWZ/ZWZ/CP-202611/reports/260816 && ls -la figures/*.png | wc -l && find figures -name "*.png" -newermt "5 minutes ago" | wc -l
```
Expected: 两计数一致（24，若某张因数据缺失 skip 则 ≤24，需确认 skip 原因与先前一致——先跑时记录 skip 情况）。

- [ ] **Step 3: 校验论文引用路径全部有效**

Run: `cd /home/ZWZ/ZWZ/CP-202611/reports/260816 && grep -oE 'figures/[^)]+\.png' 论文终稿.md | sort -u | while read f; do [ -f "$f" ] && echo "OK $f" || echo "MISSING $f"; done`
Expected: 全部 `OK`，无 `MISSING`。

- [ ] **Step 4: 校验 git 只改了 R 脚本**

Run: `cd /home/ZWZ/ZWZ/CP-202611 && git status --short`
Expected: 仅 `M reports/260816/make_report_figures.R`（PNG gitignored，不应出现）。

- [ ] **Step 5: Commit（若 Task 1-5 未逐任务提交）**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git add reports/260816/make_report_figures.R
git commit -m "feat(report): 对比类 5 图改哑铃/棒棒糖/坡图并全量重跑图集"
```

---

### Task 7: 用户目检 + 图注核对

- [ ] **Step 1: 请用户目检 5 张新图**

告知用户查看 `reports/260816/figures/` 下 5 张新图：`fig_baseline_gaps.png` / `fig_exergy.png` / `fig_mpc_before_after.png` / `fig_financial.png` / `fig_north_waste.png`。若有不满意处，逐张返回修改意见（本任务对应段落重复 Task 1-5 的替换步骤）。

- [ ] **Step 2: 核对论文图注措辞**

读 `reports/260816/论文终稿.md` 中 5 张图的图注（§5.5/§5.6/§6.2/§6.3/§7.2），确认图注描述与图的新形式无矛盾（如"柱状对比"类措辞）；如有，用 Edit 工具微调措辞（不改数字）。同样检查 `实验计划v2-虚拟场景主战场-报告.md` 是否引用这 5 张图并有同类措辞。

- [ ] **Step 3: Commit（若 Step 2 有改动）**

```bash
cd /home/ZWZ/ZWZ/CP-202611
git add reports/260816/论文终稿.md reports/260816/实验计划v2-虚拟场景主战场-报告.md
git commit -m "docs(report): 图型更新后的图注措辞核对"
```
若无改动则跳过。
