# op LP 两阶段前提根治设计——投资侧硬管容 + 容量补齐 + /validate 禁止回退 + 代表时段窗口

> 日期：2026-08-08（brainstorming 定稿 + subagent 审查 approve-with-changes，F5-F8 修正已整合）
> 前置：B3 过供热诊断（2026-08-08）排除 B3 标志——根因 = **全季运行 LP infeasible**（I-1 两阶段峰值前提不成立）+ /validate 静默回退。S6 证据链（13-zone）：主因投资定径 vel_cap 软约束（P_new SOS2 表外延允许超最大档流量）、次因 C17、额外约束族（bisect 未定位）。
> 实测并行：54-zone（xian-001 已升级）投资定径超限告警实测中（K5 加速）——§2.4 数据回来后验证。
> **术语约定（审查 F3）**：本 spec 及层 2/水力 spec 统一——"供热季" = 供暖窗口（11-01→03-31，3648h）；"供暖年" = 全年序列（11-01→次年 10-31，8760h）。op LP 的"全季"指**供热季**（运行 LP 现状时域）；层 2 扩展到供暖年。

## 1. 目标

根治两阶段峰值可行性前提（I-1）：**投资 LP 的 P_new 管径改硬约束 + 容量补齐 + /validate 禁止静默回退 + 窗口改测代表时段**——op 全季 LP 在 xian（13/54-zone）可行，两阶段闭环成立，演示正确性恢复。

- **主因修复**：投资 LP 的 P_new 管径硬限（q⁺+q⁻ ≤ 最大档 vel_cap）——超限则投资 LP infeasible（逼投资在加粗管/重新分配流量/加源容量间真权衡）
- **次因修复**：C17 口径复核（existing 豁免后 12/13 区缺口——源容量 vs 管容的归因）
- **透明化**：/validate 禁止静默回退（op LP infeasible → 报错 + baseline 字段暴露）
- **口径修复**：窗口改测冬季 medoid 周（代表时段——过渡季窗口测量语义弱）

## 2. 架构与数据流

```
thermanexus/optimization/constraints/_pipe_flow.py（主因修复）
  投资 LP：hard_pipes 从 [P_old] 扩展为 [P_old + P_new]（P_new 硬限最大档）
    ——P_new 定径前用最大档 vel_cap（DN1600 上限）作硬限：q⁺+q⁻ ≤ vel_cap_max(p)
    ——超限 → 投资 LP infeasible（不再软外延）
    ——注：SOS2 表 18 档 + 末档外延锚保留（定径成本分段不变；外延锚仅作
      数值上界，硬限约束在流量侧独立施加）

thermanexus/optimization/constraints/_peak_demand.py（容量补齐）
  现状：Σ x_cap ≥ peak_demand_mw[z] × 1.05（margin 可配置）——保留
  归因修正：S6 的"12/13 区缺口"是 siting 上界 + 管容共同限制——
  硬管容后投资自动在"区内容量 + 跨区输送（管容）+ 管径成本"间权衡

orchestration/api/routes/validate.py（禁止回退）
  op_result.status 非 optimal → 直接报错（status="infeasible" + diagnosis），
  不再回退投资典型日调度；响应新增 baseline 字段（"operation" 成功时）
  ——前端/报告能分辨口径

orchestration/core/planning.py::run_operation_pipeline（代表时段窗口）
  窗口从"供暖季开头 12h/48h"改为冬季 medoid 周（典型日时段）——
  测量有代表性，不受过渡季（Nov 初白昼需求≈0）影响
```

### 2.1 投资侧 P_new 硬管容（主因）

`_pipe_flow.py` 的容量硬约束（现 `hard_pipes = [P_old]` for investment）改为：

```python
    if _is_investment_model(model):
        hard_pipes = list(model.P)   # P_old + P_new 全硬
    else:
        hard_pipes = list(model.P)
```

**vel_cap 语义（审查 F5 钉死——管径来源规则）**：
- P_old：用场景管径（`_pipe_defs[p].diameter_mm`，现状不变）
- **P_new（投资 LP）：显式硬限 = 最大档 vel_cap**——`vel_cap_mw(d=1.6, v_max_dual_index(1.6))`（DN1600 上限）。**不得**落到 `_pipe_defs[p].diameter_mm`（forge pipe_sizing 组成值——投资 LP 构建时无 `_pipe_diameter_mm` 回填，P2-15 回填只发生在下游运行侧；naive 改 `hard_pipes=list(model.P)` 会让 P_new 硬限错用场景 def 管径）：
  ```python
  if _is_investment_model(model):
      # P_old → 场景管径；P_new → 最大档（DN1600）硬限
      for p in model.P:
          if model._pipe_defs[p].is_existing:
              d_mm = model._pipe_defs[p].diameter_mm
          else:
              d_mm = 1600.0  # 最大标准档
          vel_cap[p] = vel_cap_mw(d_mm / 1000.0, v_max_dual_index(d_mm / 1000.0), delta_t=delta_t)
  ```
- 定径后（SOS2 表）：`invested_pipe_diameters_mm` 回填的运行侧 vel_cap 用**定径管径**（现状不变）——两阶段一致性：投资侧最大档硬限 + 运行侧定径硬限，闭环成立

**关键性质**：
- 投资 LP 超最大档 → infeasible（不再软外延允许超限流量）——逼投资重分配
- 若 54-zone 拓扑固定且单管物理必须承担 >DN1600 流量 → 投资 LP infeasible（这是真问题：管网拓扑/分区粒度——需实测确认，见 §2.4）
- SOS2 表末档外延锚（1e6 MW）保留——仅定径成本分段用，硬限独立施加
- **M1 回退链交互（审查 F6 注记）**：`_solve_pipe_cost_fixed_point`（solver.py:550-670）对 z 固定后 infeasible 会"高一档重试→回退 last_good→松弛重解"，docstring 承诺"绝不让实际可行模型误报 infeasible"。硬管容下超限模型在**迭代 0（松弛）即 infeasible** → 直出 infeasible（语义正确——管容违例不是定径段选择问题，M1 链对其无效）。需测试：迭代 0 infeasible 直出（M1 不触发管容违例误判）

### 2.2 容量补齐（次因归因）

S6 的"12/13 区缺口 455-1650 MW 不可闭合"：
- 主因是**管容**（源容量在区外，跨区输送被 vel_cap/C17 卡住）而非源容量本身
- 硬管容后投资自动权衡：加粗管（成本↑）vs 减少单管承担（跨区重新分配）vs 区内加源（siting 上界内）
- `peak_demand_mw × 1.05` 保留（全季峰值兜底，与管容独立）
- **C17 口径复核**（诊断任务）：existing 型豁免 + 全季峰值小时容量缺口的归因——确认是"区内源容量不足"还是"跨区输送受限"，按结论决定是否调整 C17 豁免/参数

### 2.3 /validate 禁止回退 + baseline 暴露

`validate.py` 现 `use_operation = op_result.status in ("ok", "optimal")`，False 时回退 inv_model 典型日调度（静默）。改为：

```python
    use_operation = op_result.status in ("ok", "optimal")
    if not use_operation:
        # 禁止静默回退（B3 诊断建议①）——op LP infeasible 直接报错，
        # 两阶段前提修复后此分支应不再触发
        return {
            "scenario_id": scenario_id,
            "status": op_result.status,
            "objective": op_result.objective,
            "solver_time_s": op_result.solver_time_s,
            "slack_report": op_result.slack_report,
            "diagnosis": asdict(diagnose_infeasible(
                stage="operation",
                conflict_hints=_infer_conflict_hints(op_result.slack_report),
                detail="I-1 two-stage peak feasibility premise violated — "
                       "operation LP infeasible (no fallback)",
            )),
            "baseline": None,  # 失败时无基线（审查 F8：失败分支 baseline 置 None）
            # ... 空壳键齐备（与现有 infeasible 返回同模式）
        }
    # 成功路径：响应带 baseline="operation"（口径标注）
```

- 响应新增 `baseline` 字段（"operation"——成功时；**None**——失败时报错，审查 F8）
- **前端契约（开工前钉死，审查 F8）**：`orchestration/api/schemas.py` 的 validate 响应模型加 `baseline: str | None` + `alias_generator`；`frontend/types/scenario.ts` 同步（cross-stack 硬规则——Pydantic 改先改 TS）
- 策略回退（NN→LP）不受影响——那是控制层回退，非基线回退

### 2.4 代表时段窗口（medoid 周）

`validate.py` 的窗口**位置**从"供暖季开头"改为**冬季 medoid 周**（审查 F7 更正：`validate.py:377 window_hours 默认已是 168`——一周；实际改动是窗口**位置**，非时长）：

- 取法：`select_typical_days` 的 medoid 日（现有聚类结果）——取冬季代表日连续 7 天（或 medoid 日所在周），窗口起点从季初（Nov 1，过渡季白昼需求≈0）移到 medoid 周
- 语义：测量代表时段的带内率——不受过渡季影响
- 注：op LP 根治后"调度-气象匹配"已自然修复（回退不再发生）；窗口修复是独立的口径改善（测量有代表性）
- 实现点：validate 闭环的窗口位置选择（`_mpc_windows` / `shifted_weather_profile` 装配起点）——具体以代码现状为准

### 2.5 实测验证回填（2026-08-08 完成，批次 0.1.38 验收）

**13-zone（xian-legacy-001）联动验收 ✅**（批次 0.1.38）：
- 投资 LP optimal（58.4s，29 管 125-1600mm 无超限）→ **op 全季 optimal（391.5s）——两阶段前提首次成立**
- 水力后验：velocity_high **清零**（max 2.84 m/s < v_max_dual_index 3.5，阈值同源后）；残差 5.6e-4（100 次 Hardy-Cross 收敛）
- 遗留：legacy 管网泵扬程 209m > 配置 50m（既有结构问题，非本 spec 范围）

**54-zone（xian-54-001）K5 实测——推翻 vel_cap 主因假设（重要）**：
- 投资 LP optimal 371.8 亿（701.3s），146 管 **0 超限**（max 765.2 MW @pipe20/DN1600，占 861.6 MW 的 89%）——**I-1 前提在 54-zone 成立**（S6 的 vel_cap 机理不适用）
- **op 全季仍 infeasible**（1036s 非快速失败）——投资定径/场景管径两口径均不可行 → **vel_cap 非 54-zone 主因**
- **逐族停用扫描定位**：仅 `capacity_limit` 停用 → kOptimal（109.5s）——真因 = **capacity 族（C12 high_grade 高温级容量不足）**：zone 19 coal_chp 310 MW < 0.2×峰值 1857 MW = 371.4 MW 高温需求（157 小时缺额，最大 61.4 MW）；K5 典型日切片漏全季高温级峰值 → 总容量够（87.5 vs 83.3 GW，1.05×）但**高温级按源容量不足**
- **结论**：13-zone 是 vel_cap 机理（本 spec 主修复有效）；54-zone 是 capacity 族机理（需补充修复维度——见 §2.6）

### 2.6 54-zone capacity 族修复（批次 0.1.38 补充发现）

54-zone op infeasible 真因 = C12 high_grade（高温级需求由高品位源承担）× capacity_limit（高温级容量不足）：

- **机理**：K5 典型日切片漏全季高温级峰值（zone 19 coal_chp 310 MW < 0.2×峰值 1857 MW）——投资层总容量按 1.05× 全季峰值兜底，但**高温级子容量**未单独兜底
- **修复方向**（实现时定）：投资 LP 的 peak_demand 约束按品位分级（高温级 ≥ 高温峰值 × margin）或 C12 高温级容量上界复核
- **状态**：本 spec 主修复（vel_cap）已交付；capacity 族修复为后续任务（批次 0.1.39 或独立）

## 3. 测试

- `tests/test_constraints/test_pipe_flow.py`：投资 LP 含 P_new 时硬限生效（构造超限流量 → infeasible；不超 → optimal）；P_old 行为不变
- `tests/test_constraints/test_peak_demand.py`：容量补齐归因（硬管容后跨区输送受限场景 → 投资权衡加源）
- `orchestration/tests/test_api_validate.py`：op LP infeasible → 返回 status=infeasible + diagnosis（**不再回退**）；成功 → baseline="operation"
- `orchestration/tests/test_api_operation.py`：medoid 周窗口装配正确
- 回归：`tests/test_investment.py`、`tests/test_operation.py`、`tests/test_solver.py` 全绿（定径不动点路径不破坏）
- 全量：现有 1950+ 测试 + 新测试（--cov-fail-under=80）

## 4. 版本与文档

- 版本 0.1.37 → **0.1.38**（四处）
- `docs/demo/b3-summer-periods.md`：op LP 根治完成注记（两阶段前提成立，/validate 不再回退）
- `docs/demo/s6-seasonal-storage.md`：遗留 §6 更新（13-zone 证据 → 修复后状态）
- validate 响应 schema + frontend TS 同步 baseline 字段

## 5. 验收标准

1. xian-001（54-zone）投资 LP + op 全季 LP 均 optimal（I-1 前提成立）
2. /validate 闭环：成功路径 baseline="operation"；op infeasible → 报错不回退
3. 窗口 = medoid 周（带内率测量代表时段）
4. 投资 LP 硬管容：超最大档 → infeasible（测试断言）；不超 → optimal
5. 全量回归 + 版本 0.1.38
6. S6 遗留闭环（13-zone 证据标记为已修复）

## 6. 已知边界（本 spec 不含）

- 管网拓扑/分区粒度复核（若 54-zone 硬管容后 infeasible——另行设计）
- "以电定热"建模（讲座缺口 #3）——独立任务
- 水力工况后验修复（讲座缺口 #2，Hardy-Cross 36 管违规）——独立任务
- C17 口径复核的约束调整（若归因结论需要——诊断任务先出结论）
- op LP 性能优化（54-zone 全季 ~3h——profiling 已确认瓶颈在 solve，属性能优化任务）
