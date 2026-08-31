# S2 Spec — forge 装配：造价单源化 + 运行 ΔP 回填 + 场景重生成

> 日期: 2026-08-05 | 修订: v2（审阅修订：单源化落点钉死 contracts/、物性常量纳入、JSON 键名修正、
> delta_p_pa 落点钉死、验收表述、pipe_sizing 表决策）| 依赖: S1（契约与表生成函数）

## 1. 目标

S1 在模型层内置 `_pipe_cost_table` 纯函数生成造价表。S2 完成：(a) 选径/造价/DN 序列
**单源化**（forge 与模型层共用同一公式与物性常量，防漂移）；(b) 运行 LP 的 ΔP 常数回填字段
定义与落盘；(c) 4 城 + virtual-small 场景重生成。

## 2. 事实基础（2026-08-05 实证）

- forge/pipe_diameter.py：DN 序列 18 档至 1600 + 式 4-2/4-12（λ=0.11(K/d+68/Re)^0.25）+ 双指标
- forge/pipe_cost.py：`pipe_cost_CNY_per_m = 600 + 2.0·D`（土建 + 材料∝D），零调用点（待接入）
- 场景 JSON（**键名修正 v2**）：顶层 `network_params`（snake_case，75/45/10）；
  `spatial.network.pipes` 元素键 `from_zone`/`to_zone`/`length_m`/`diameter_mm`/`is_existing`
  （`PipeDef` 的 `validation_alias="from"` 是 API 层 camelCase 别名，落盘文件用字段名）
- 4 城场景为 gitignored 派生产物（重生成会覆盖，README 有 virtual-small DN 表可重放）
- **物性常量三处分歧（P1）**：forge 4186/975/0.4e-6 vs optimization `_network.py:73`
  4184/980 vs physics/network.py:257 4184/980——单源化范围必须覆盖 cp/ρ/γ/K

## 3. 规格

### 3.1 造价单源化（落点**钉死**：contracts/ 物理常量模块）

- **新模块 `contracts/pipe_physics.py`**（或等价名）：纯 stdlib math + 常量，**零 import
  其他 contracts 子模块**（遵循 config_defaults.py 纯常量先例——"contracts 纯 Pydantic"
  表述已被该先例软化，真正硬约束是零内部依赖 + 外部仅 Pydantic/NumPy/标准库）：
  - `DN_MM`：18 档序列（100-1600）
  - 物性常量：**cp=4186**（教科书 4.186 kJ，forge 已选）、ρ=975、γ=0.4e-6、K=0.5mm
    （与 _network.py/physics 的 4184/980 分歧由一致性测试钉死——注记"0.05%/0.5% 量级差异，
    取 4186/975 为权威"）
  - `pipe_cost_cny_per_m(d)`：600 + 2.0·D
  - `specific_friction_pa_per_m(flow_kg_s, d_m, rho, cp)`：式 4-2/4-12（阿里特苏里）
  - `diameter_for_flow_mm(w_mw, v_max, rho, cp, delta_t)`：定径公式
- **删除**原 spec 的"forge 导出 + 启动注入/反向契约"两个选项（P1：两者均违背
  "optimization 禁止 import forge"；注入方案实现丑陋易漂移）
- **范围声明（P1）**：单源化只覆盖 LP/forge 族公式（阿里特苏里）；physics/network.py 的
  **f=0.02 布莱修斯近似是验证层独立模型**，保留并注释说明——"逐断点相等"测试不跨域
- **pipe_sizing.py 第二套 DN 表（P2 决策）**：`forge/pipe_sizing.py:30` 的 _CHINESE_DN_TABLE
  （200-1200，LP 枚举域）**本次不动**——枚举域 ≠ 设计域（SOS2 表用 18 档 CHINESE_DN_MM，
  S1 已定）；两表分离注明理由
- 一致性测试：对每个 DN 断言共享函数输出相等（R/capacity/cost 三原语）+ 固定场景集成对照
  （**域不同的两张表不可元素级相等——原"逐断点相等"表述废弃，P2**）

### 3.2 运行 ΔP 常数回填

- **字段落点钉死：`PipeDef.delta_p_pa: float | None = None`**（每管设计压降 [Pa]；
  `extra="ignore"` 保证旧 JSON 不受影响）——不选 NetworkConfig（并行列表别扭）
- 公式链（**显式引用单源化模块**，防实现期手写第三份 R 公式）：
  `投资层 w_p 解出 → d = diameter_for_flow_mm(w_p) → ΔP = specific_friction_pa_per_m(峰值流量) × L_p`
  口径：该管**峰值流量**下满流压降（保守，与 S1 泵耗口径一致）
- 来源与回退：投资 LP 解出后回填（S2 重生成落盘）；无投资解时用 forge 初始管径计算；
  字段缺省时运行 LP 用初始管径计算（S1 已定义回退）

### 3.3 场景重生成

- 顺序：S3 新分区完成后重生成（避免两次重生成）——S2 与 S3 的合流点；若 S3 延期，
  S2 可先用现状分区重生成（保证 S1 验收可跑），S3 后再次重生成（**每次重生成均需回填
  delta_p_pa——每次跑投资 LP，成本可接受**）
- 重生成后验证：场景 JSON 校验（ScenarioModel.model_validate）+ 管径不再清一色 300
  （backlog #4 产物保持）+ LP 可跑（S1 验收联动）
- README 维护记录更新（DN 表重放）

## 4. 验收标准

1. contracts 单源化模块（cp=4186/975 权威）+ 共享原语级一致性测试绿（R/capacity/cost 逐 DN）
2. 场景 JSON 含 delta_p_pa（或缺省回退路径测试绿）
3. 4 城 + virtual-small 重生成 JSON 通过校验且 LP 可行
4. 全量回归（pytest/ruff/mypy）
