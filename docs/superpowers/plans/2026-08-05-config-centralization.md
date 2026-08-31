# Plan: 子项目 3 配置集中/去硬编码

> 2026-08-05 | 依据 HANDOFF §2「配置全景 + scenario.json 出处」与 8/5 侦察报告 | 执行方式：worktree feat-config-central + subagent-driven 双审

## 背景

四层配置现状：contracts 契约默认（Field default）→ data/config/*.yaml（用户可调旋钮）→ 场景 JSON → 硬编码残留。侦察发现 7 类问题：3 个死代码 + 3 处双源分歧（carbon_price 0.0 vs 80.0、PricingModel 25.0 双写、燃料价三方重复）+ 2 处反向依赖（orchestration→api）+ 1 处文档过期引用。

**权威源决策（controller）**：
- 纯常量魔法值 → `contracts/config_defaults.py` 集中（contracts 是全依赖图根，三方可共享；thermasim/composer 不能互相 import）
- 用户可调旋钮 → 保持 data/config/*.yaml（forge 装配层）
- `carbon_price` 分歧：contracts 默认 0.0 是"未指定"语义，yaml 80.0 是 forge 装配默认——不强行统一值，改为**单一引用源**（contracts 常量被 yaml 生成方引用，注释互相指向，消除漂移风险）
- 合成气象 T_out=5.0：internal 模式设计行为（无 station 数据兜底），参数化到 contracts 常量，**不改装配路径**（行为保持，测试不破）

## Tasks

### T1: `_load_techno_economic` 去重（零风险）
- 删死副本：`api/routes/compare.py:29`、`diagnostics.py:30`、`pareto.py:24`（无调用，行为与 contracts 版逐字符一致）
- 活副本改 import：`routes/mpc.py:31`（:110 调用）、`routes/operation.py:28`（:60 调用）→ `contracts.scenario.load_techno_economic`
- `orchestration/assemble.py:131`：同样改 import contracts 版，调用点 :238 加 `TechnoEconomicConfig.model_validate(...)` 适配（raw dict → typed）
- 验证：行为不变（缺文件兜底路径一致），全部相关测试绿
- 文件：routes/compare.py, diagnostics.py, pareto.py, mpc.py, operation.py, orchestration/assemble.py

### T2: 共享常量模块 `contracts/config_defaults.py` + 双源分歧
- 新建 `contracts/config_defaults.py`：合成气象默认（T_out=5.0、wind=2.0、参考年逻辑）、carbon_price 默认（0.0，注释指向 scenario_defaults.yaml 80.0）、PricingModel area 价 25.0、ComfortConfig T_min/max 18/22、BuildingArchetype setpoint 20.0（与 sim_spec BUILDING_TYPE_DEFAULTS 交叉引用）
- `contracts/scenario.py`：`ScenarioModel` L1059 与 `Config` L1137 的重复 `PricingModel(mode="area", ...)` 默认实例→引用共享常量/单一构造；相关 Field 默认引用常量
- 验证：pytest tests/test_contracts + 受影响套件绿；无行为变化（值不变，仅引用集中）
- 文件：contracts/config_defaults.py（新）、contracts/scenario.py

### T3: 燃料价三方重复（scenario_defaults.yaml / composer/constants.py / thermasim server.py）
- thermasim/api/server.py:99-103 `_default_pipeline_params` 的 300/200/120/650 字面量 → 引用 `contracts/config_defaults.py` 价格常量（thermasim 只允许 contracts 依赖 ✓）
- composer/constants.py:81-84 保持现状（已有 test_config_consistency 锁 yaml）→ 改从 config_defaults 引用（或 re-export 保兼容，minimal diff 优先）；新增 `NATIONAL_BIOMASS_PRICE=200.0` 消除缺项
- 验证：tests/composer/test_config_consistency.py 绿；thermasim /simulate/init 兜底路径测试绿
- 文件：thermasim/api/server.py、composer/constants.py（+ 一致性测试如需要）

### T4: mpc.py 合成气象硬编码参数化
- `api/routes/mpc.py:114-137` 合成气象块：T_out=5.0（:123）、wind=2.0（:135）、参考年 2024（:126 与 :44-48 `_heating_season_hours`）→ 引用 `contracts/config_defaults.py` 常量；2024 年改为动态当前年
- 行为保持：internal 模式合成气象输出不变（值不变）
- 验证：tests/test_api_mpc.py 绿（断言合成行为不破）
- 文件：api/routes/mpc.py

### T5: thermasim server.py 其余默认参数清理（可选收尾）
- `_default_pipeline_params` 的 3 天采暖季/tech_mix 等兜底保留（deprecated 路径，兼容行为）；仅清理价格字面量（T3 已含）
- 若 T3 后无剩余：T5 标记 no-op

### T6: CLAUDE.md 过期引用
- CLAUDE.md:152 `uv run python scripts/run_all.py --config config/default.json`（文件已删于 9c29fe8）→ 替换为真实可用命令（`uv run python -m composer compose 西安` 等现行命令或删除该行）
- 文件：CLAUDE.md

### T7: `_paths` 反向依赖上移（终审 Minor-1）
- 新建中性模块（thermanexus/config/ 或 thermanexus/data/，由实施者按依赖规则定）承载 `scenario_path`/`scenario_dir`/`_derived_root` 等路径函数
- `api/routes/_paths.py` 改为 re-export（11 个路由 import 不变，零影响）
- `orchestration/assemble.py:225` 改 import 中性模块（消除 orchestration→api 反向依赖）
- 验证：import 链测试/全路由测试绿
- 文件：新模块、routes/_paths.py、orchestration/assemble.py

## 顺序与依赖

T1 → T2 → T3 → T4 → T6 → T7（T1-T6 相互独立可并行审；T7 独立收尾）。全部完成后：受影响全量回归 → final review → merge main + push。

## 验证清单（每个任务）

- ruff + mypy --strict（受影响包）+ 相关测试套件
- 无行为变化原则：值不变、仅引用集中（carbon_price 例外：只统一引用源，不改变任何路径的有效值）
- 版本：功能改动完成后 pyproject + frontend/package.json + package-lock 0.1.18 → 0.1.19
