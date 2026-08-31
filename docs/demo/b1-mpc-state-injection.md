# B1 报告——C7 注入 MPC 当前室内状态（xian 欠热主修复）

> 对齐：S8 间歇性适配核查报告（`s8-intermittency-adaptation-review.md`）§4
> 显式 backlog B1 + HANDOFF 2026-08-07 backlog B1。
> 数据来源：单元测试（tests/test_base_model.py::TestTIndoorInitOverride、
> tests/test_constraints/test_comfort.py、tests/test_mpc.py）+ wuhan 48h
> 闭环复测（`scripts/b1_wuhan48_retest.py`，orchestration 进程内闭环，
> LP 模式，seed=42 引擎）。
> 记录日期：2026-08-07。

## 1. 问题

`_comfort.py` TODO（终审 2026-08-05 确认 origin/main 同存）：C7 初始条件
`T_indoor[0,z] == T_indoor_init[z]` 钉在 **设定值**（`_base_model.py` 用
`building_T_setpoint_C` 初始化），而 MPC 闭环的真实室内状态由 2R1C 观测回喂
（`orchestration/core/closed_loop.py`）——LP 预测从设定值起步而非实测状态，
与状态推进产生分歧。后果（S5 实测签名）：欠热 75.6%、wuhan 48h 闭环带内
命中率 3.4%（多轮 0.8–6.4%）——LP 以为室温已到设定值而零供热，真实冷态
被静默忽略。

## 2. 修复

| 文件 | 改动 |
|------|------|
| `thermanexus/optimization/_base_model.py` | `_build_base_model` 新增 keyword-only `t_indoor_init: Sequence[float] \| None`——提供时 `T_indoor_init` 用实测状态初始化（长度校验 ≠ zone 数抛 ValueError）；缺省回退设定值（投资/运行 LP 口径不变） |
| `thermanexus/optimization/constraints/_comfort.py` | 舒适带上下界跳过 t0（`T_indoor_init` 存在时）——初始点来自测量而非约束（标准 MPC 状态约束语义）；带外冷态（S5 实测 14.9–16.6 °C < T_min）下 LP 仍可行并驱动恢复 |
| `thermanexus/control/mpc.py` | `_step_lp` 传 `t_indoor_init=list(state.T_indoor)`——闭环每步 LP 从实测状态起步 |

设计语义：

- **初始点不约束**：MPC 标准做法——实测初始状态是已知输入，舒适带只约束
  控制轨迹 t>t0。否则带外状态（欠热冷态）直接 LP infeasible → fallback
  （评审 P0-3 显式报错），修复无从谈起。
- **恢复路径**：钉 T_in[0]=实测、T_in[1] ≥ T_min 硬约束 → LP 必须 hour-0
  补热恢复（C2 热平衡决定）。单步恢复是硬约束 MPC 的固有行为；软带/多步
  恢复惩罚列为 follow-up（非 B1 范围）。
- **回归面**：投资 LP 无 x_T_indoor（工厂早退）；运行 LP t0=设定值 ∈ 带内
  （t0 边界原为非绑定，跳过无行为变化）；`/mpc` 路由设定值起步的开放回路
  演示口径不变（state==setpoint 时注入为无操作，有回归测试锁定）。

## 3. 单元测试

- `test_default_init_from_setpoint` / `test_override_init_from_mpc_state` /
  `test_override_length_mismatch_raises` / `test_override_ignored_without_building_params`
- `test_c7_bounds_skip_first_timestep_when_init_present`（带外钉值 LP 可行）
- `test_step_lp_injects_state_into_initial_condition`（state=16 °C 带外冷态 →
  hour-0 补热 ≈87.5 MW 恢复至带内，T_indoor_pred[0]≈18.0，独立复建一致）
- `test_step_lp_state_at_setpoint_matches_baseline`（注入为无操作回归）

## 4. wuhan 48h 闭环复测（验收锚，S8 §4 B1）

- 基线（修复前，S8 review §3）：48/48 步 LP optimal，带 [18,22]°C 命中率
  **3.4%**（多轮 0.8–6.4%），全部偏冷无偏高（最低 9.05 °C）。
- 复测（修复后，`scripts/b1_wuhan48_retest.py`，同源 ERA5 气象 + 引擎
  seed=42，与 S8 同口径）：

| 指标 | 修复前（S8 §3） | 修复后（B1） |
|------|----------------|-------------|
| 带 [18,22]°C 命中率 | **3.4%**（0.8–6.4%） | **38.6%**（241/624 zone-hour，**11.4×**） |
| 48/48 步 LP optimal | ✅ | ✅（无 fallback，P0-3 未触发） |
| 观测温度范围 | 最低 9.05 °C（全偏冷） | [12.27, 22.57] °C（恢复可见） |
| 舒适违例数 | — | 383/624（61.4%） |

**验收判据"带内显著提升"达成**（3.4% → 38.6%）。残余欠热来源（非 B1
范围）：冷态 warm-up（S8 backlog B2 同源问题）+ 引擎 2R1C/噪声路径与
LP 1R1C 假设的差异 + 气象随机游走（B4 backlog，跨 seed 口径）。

## 5. 审查与后续

- 代码审查（2026-08-07，SDD 双审）：Ready——无 Critical/Important 缺陷。
- follow-up（非 B1 范围）：软舒适带/多步恢复惩罚；t0-skip 锚定注入标记
  （当前语义对称无害）；warm-up 口径（S8 backlog B2 同源问题）。

## 6. 遗留

- wuhan 48h 数字受气象随机游走影响（B4 backlog：跨 seed 口径）。
- xian-001 升级 54 zone 后（S4 收口）需以新场景复测 xian 欠热指标。
