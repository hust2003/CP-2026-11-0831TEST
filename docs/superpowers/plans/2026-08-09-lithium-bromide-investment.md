# 层 2 第二批：溴化锂制冷容量投资实现计划（批次 0.1.41）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 溴化锂吸收制冷机组容量投资决策——新源技术 absorption_chiller 进投资 LP，制冷段需求由机组出力满足（COP 折算），南方场景冷热联供投资闭环。

**Architecture:** 源技术经 `technologies.sources`（SourceParams）→ 投资模型 x_new。溴化锂 = 新源技术（absorption_chiller）加入场景 + 制冷段 C2 需求项（层 2-1 已通）由它满足。**关键设计点**：制冷段需求是"网络侧热需求"（层 1 已按 cooling_load/COP 折算）——溴化锂机组出力直接满足该需求（1:1），无需再折算；COP 体现在需求侧折算已含。

**Tech Stack:** Python 3.14, Pyomo, HiGHS, pytest。

**Spec:** `docs/superpowers/specs/2026-08-08-layer2-southern-cooling-model-design.md` §2.2（制冷容量投资——本批实现）+ §2.3（源侧制冷模型）。

---

## 背景（依赖已交付）

- 层 1（0.1.37）：`cooling_demand` 标志 + `generate_annual_demand`（制冷需求 = cooling_load/absorption_cop 网络侧热需求）+ 集中供冷口径（仅公共建筑）
- 层 2-1（0.1.39）：运行 LP 供暖年时间扩展——制冷需求进 C2（正需求项，对称供暖），wuhan 全季 optimal
- **本批**：溴化锂机组容量投资——制冷需求由新源技术满足

## 关键语义决策（实现前对齐）

1. **溴化锂作为源技术**：`technologies.sources["absorption_chiller"]`（SourceParams：capex/opex/grade=T_max）→ 投资 LP x_new 决策。制冷段需求（C2 正需求项）由 x_out[absorption_chiller] 满足。
2. **COP 折算位置**：层 1 已把制冷折算为网络侧热需求（cooling_load/COP）——机组出力 1:1 满足需求，COP 不再二次折算（避免双重计数）。**注**：这是"热源输入 → 制冷输出"的 COP 语义在需求侧已体现（网络侧热需求 = 制冷负荷/COP 即热源需输入的热量）。
3. **品位**：溴化锂由高品位热源驱动（CHP 余热）——但作为独立源技术，其"热输入"从哪来？**简化**：absorption_chiller 的 fuel_cost=0（驱动热源视为余热/CHP 耦合留 0.1.41 后续），capex/opex 计入。答辩按"余热驱动溴化锂"叙事。
4. **制冷段仅制冷**：溴化锂机组只在制冷段出力（供热季不出力）——约束或自然（制冷需求只在制冷段）。

---

## 文件结构

| 文件 | 职责 | 动作 |
|---|---|---|
| `contracts/scenario.py` | 溴化锂默认参数（或示例场景配置） | Modify（按需） |
| `thermanexus/optimization/constraints/_electric_balance.py` | 溴化锂电耗（若为电驱动）——本批燃料=0 则无 | Modify（按需） |
| 场景 JSON（wuhan-001） | 加 absorption_chiller 技术 | Modify（data/derived，gitignored 本地） |
| `tests/` | 溴化锂投资测试 | Modify |
| `docs/demo/s8-three-scenario-coverage.md` | 溴化锂容量注记 | Modify |

---

## Task 1: 溴化锂源技术接入投资 LP

**Files:**
- Modify: `contracts/scenario.py`（如需要默认参数）
- Modify: 场景 JSON（wuhan-001 加 absorption_chiller）
- Test: `tests/test_investment.py` 或 `tests/test_constraints/`

- [ ] **Step 1: 读现状** — 读 SourceParams（contracts/scenario.py:41-130）字段（grade/capex/opex/fuel_cost）；读 `_base_model.py` 的源集构建（technologies.sources → model.I + Params）；读投资 LP 的 x_new 决策与 siting 上界（investment.py:43-60）。

- [ ] **Step 2: 构造溴化锂源配置** — wuhan-001 场景 JSON 的 `technologies.sources` 加：

```json
"absorption_chiller": {
  "T_max_c": 90.0,
  "grade": "high",
  "capex_CNY_per_kW": 800.0,
  "opex_fixed_CNY_per_kW_year": 20.0,
  "opex_variable_CNY_per_MWh": 5.0,
  "fuel_cost_CNY_per_MWh": 0.0,
  "efficiency": 1.0
}
```

（数值为工程合理估计——溴化锂机组造价 ~800 CNY/kW 制冷，答辩注记参数源。**实现时核对 SourceParams 字段名**。）

- [ ] **Step 3: 写失败测试**：

```python
def test_lithium_bromide_capacity_investment() -> None:
    """溴化锂机组容量决策——制冷段需求驱动投资。"""
    # wuhan cooling_demand 场景：投资 LP → x_new[absorption_chiller] > 0
    # （制冷段峰值需求存在时）；无制冷需求 → 0（或极低）
    ...
```

- [ ] **Step 4: 跑测试验证失败** — 期望 FAIL（x_new[absorption_chiller] 不存在或为 0）。

- [ ] **Step 5: 实现** — 核对溴化锂作为源技术的完整链路是否开箱即通（SourceParams → 模型 I 集 → x_new → C2 制冷需求项）：
  - 若通：只需场景 JSON 加技术 + 测试
  - 若不通（如品位/温度映射问题）：按实际修改约束（report 而非盲改）

- [ ] **Step 6: 跑测试验证通过** — 期望 PASS。

- [ ] **Step 7: Commit**

```bash
git add contracts/scenario.py data/derived/wuhan-001/scenario.json tests/
git commit -m "feat(optimization): 溴化锂吸收制冷机组容量投资——absorption_chiller 源技术（层 2 第二批）"
```

---

## Task 2: COP 敏感性分析（答辩素材）

- [x] **Step 1: COP 敏感性** — absorption_cop ∈ {0.7, 1.0, 1.3}：投资容量变化（制冷段需求随 COP 反比——COP 高 → 网络侧热需求小 → 容量小）。记录数据表（答辩素材）。**实测（2026-08-09，独立进程复跑逐位一致）**：需求侧严格 1/COP（wuhan 夏季网络侧峰值全区 1180.2/826.1/635.6 MW）；1-zone fixture 容量精确反比 19.54/13.68/10.52 MW（比值 1.4286/1.3）；wuhan 13-zone 总量 91.0/109.2/123.9 MW **非单调**——经济平坦性检验（COP 1.0 固定 0 → +1.17%，均匀固定 109 MW → −0.20%）：源-网耦合 LP 中容量近中性，不作 1/COP 论证依据（数据表在 `docs/demo/s8-three-scenario-coverage.md` §3 注记 7 + `data/derived/profiling/lithium-bromide-cop-sensitivity.json`）。

- [x] **Step 2: 场景级验证** — wuhan-001（cooling_demand=true + absorption_chiller）：投资 LP optimal（含溴化锂容量 109.2 MW @COP 1.0，供热季出力恒 0）、**op 全季 8784h optimal**（solver 1235 s；供给 gas_boiler 1361.5 GWh + absorption_chiller 724.7 GWh 全在制冷段，舒适违规 0；SLURM 3672，`scripts/run_wuhan_full_year_validation.py` 复跑）。

- [x] **Step 3: 版本 0.1.41**（四处：pyproject/uv.lock/package.json/package-lock）

- [x] **Step 4: 文档** — `docs/demo/s8-three-scenario-coverage.md`：溴化锂容量注记 + COP 敏感性表（已补全并如实注记 13-zone 非单调 + 平坦性检验）。

- [x] **Step 5: 全量回归** + 验收报告。**2000 passed / 40 failed（--ignore=test_pipe_cost_objective.py）**——40 个失败全部为已知进程内 HiGHS 状态污染 flake（直连 `pyo.SolverFactory("appsi_highs").solve()` simplex 求解毒化后续 IPM，`tests/test_solver.py` docstring 同款注记；基线 00e3a8b 同现、逐项隔离复跑通过），Task 1/2 零新增失败。

---

## Self-Review 记录

**Spec 覆盖**：§2.2 制冷容量投资 → Task 1（吸收_chiller 源技术）+ Task 2（COP 敏感性）；§2.3 源侧制冷模型 → Task 1（COP 已含需求侧，机组 1:1）。**占位符**：SourceParams 字段名/场景结构以实际为准（已注记）。**类型一致**：absorption_chiller 作为 SourceParams 键（contracts → 模型 I 集 → x_new 一致）。
