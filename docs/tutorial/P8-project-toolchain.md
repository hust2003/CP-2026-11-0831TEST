# P8 项目工具链：Pyomo, HiGHS, ONNX, Docker

> 面向：全体（能源 + 数学，Python 开发者与初次接触本栈的组员）
> 目标：从零到完成一次完整优化运行，理解每一层工具在项目中的角色

---

## 1. Pyomo 建模框架

### 1.1 Pyomo 是什么

Pyomo 是一个 Python 优化建模库，允许用户以 Python 语法声明变量、约束和目标函数，然后调用外部求解器求解。它的核心价值在于**求解器无关接口**——同一套模型代码可以通过一行 `SolverFactory` 更换底层求解器（HiGHS / Gurobi / COPT / CBC），无需改动模型的数学结构。

在 ThermaNexus 中，Pyomo 承担三个阶段的 LP 建模：

| 阶段 | 时间尺度 | 变量数 | 典型求解时间 |
|------|---------|--------|------------|
| 投资 LP | 典型日 144--576 h | ~40K | <10 s |
| 运行 LP | 全采暖季 3624 h | ~250K | 30--120 s |
| MPC | 48 h 滚动 | ~5K | <0.5 s |

### 1.2 最小工作示例

以下是一个 2 热源 1 区域的供热调度 LP，展示了 Pyomo 的五个核心元素：

```python
import pyomo.environ as pyo

# 1. 创建 ConcreteModel（数据已在 Python 中，非外部文件）
model = pyo.ConcreteModel()

# 2. 索引集
model.sources = pyo.Set(initialize=["coal_chp", "air_source_hp"])
model.time = pyo.Set(initialize=range(24))

# 3. 参数 (Param)
model.demand = pyo.Param(model.time, initialize=lambda m, t: 100 + 20 * (t % 8))
model.cost = pyo.Param(model.sources, initialize={"coal_chp": 120, "air_source_hp": 80})
model.capacity = pyo.Param(model.sources, initialize={"coal_chp": 150, "air_source_hp": 60})

# 4. 变量 (Var) —— 有上下界
model.x = pyo.Var(model.sources, model.time, domain=pyo.NonNegativeReals)

# 5. 约束 (Constraint) —— 用 Python 函数定义 rule
def demand_rule(m, t):
    return sum(m.x[i, t] for i in m.sources) == m.demand[t]
model.demand_balance = pyo.Constraint(model.time, rule=demand_rule)

def capacity_rule(m, i, t):
    return m.x[i, t] <= m.capacity[i]
model.capacity_limit = pyo.Constraint(model.sources, model.time, rule=capacity_rule)

# 6. 目标函数 (Objective)
model.obj = pyo.Objective(
    expr=sum(m.cost[i] * m.x[i, t] for i in m.sources for t in m.time),
    sense=pyo.minimize,
)

# 7. 求解
solver = pyo.SolverFactory("appsi_highs")
result = solver.solve(model)
print(f"Status: {result.solver.termination_condition}")
print(f"Objective: {pyo.value(model.obj)}")
```

关键点：
- `ConcreteModel` 而非 `AbstractModel`——项目中的数据已经在 Python 内存中（NumPy 数组、Pandas DataFrame），不需要从外部 `.dat` 文件加载。
- `Set` 和 `Param` 提供索引能力——在 250K 变量规模的模型中，Pyomo 自动为每个 `(t, i, z)` 元组创建变量实例。
- `rule` 函数签名是 `(model, index1, index2, ...)`，Pyomo 在构建约束时自动迭代索引。
- `pyo.value()` 在求解后提取变量数值——用于结果分析。

### 1.3 项目中使用的 Pyomo 高级特性

**SOS2 约束（分段线性化）**。ThermaNexus 的核心架构决策之一是纯 LP（不含混合整数变量）。所有非线性关系（COP 曲线、管段热损、储热分层）通过 SOS2（Special Ordered Set of type 2）分段线性化。HiGHS 原生支持 SOS2，Pyomo 通过 `SOSConstraint` 暴露：

```python
# 1D SOS2: y = f(x)，x 落在断点之间
model.x_sos = pyo.Var(range(n_breakpoints), within=pyo.NonNegativeReals)
model.y_sos = pyo.Var(range(n_breakpoints), within=pyo.NonNegativeReals)
model.pick_x = pyo.SOSConstraint(rule=lambda m: [m.x_sos[i] for i in m.sos_idx])
model.pick_y = pyo.SOSConstraint(rule=lambda m: [m.y_sos[i] for i in m.sos_idx])
```

**对偶变量（Shadow Prices）**。求解后通过 `model.dual` 获取每个约束的影子价格——用于 LLM 协驾模块解释"为什么选这个方案"：

```python
model.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT)
for c in model.component_objects(pyo.Constraint, active=True):
    for idx in c:
        dual_val = model.dual.get(c[idx])
```

**目标函数分离**。ThermaNexus 的目标函数不在模型构建时设定——`solve()` 在求解前根据参数 `objective="cost"` 或 `objective="emission"` 动态添加。这支持 epsilon-约束法的反复重解。

---

## 2. HiGHS 求解器

### 2.1 为什么选 HiGHS

HiGHS 是爱丁堡大学开发的开源线性优化求解器（MIT 许可证），在纯 LP 的单纯形法性能上与商业求解器差距已缩小到 2--5 倍以内。对 ThermaNexus 而言，三个关键优势决定了选择：

1. **开源零依赖成本**。挑战杯提交方案必须能被评审方完全复现——不能依赖需要商业许可证的求解器（Gurobi / COPT）。HiGHS 通过 `uv sync` 即可安装，评审方在任何机器上都能运行。

2. **原生 SOS2 支持**。这是启用纯 LP 策略的关键——ThermaNexus 用 SOS2 替代二进制变量实现分段线性化，避免了 MILP 在城市级规模（30 节点 x 14 热源）的分支定界爆炸。HiGHS 的 SOS2 实现直接处理分支策略，无需外部预处理。

3. **单机性能充足**。在 250K 变量、200K 约束的全采暖季运行 LP 上，HiGHS 求解 30--120 秒——在可接受范围，且远低于竞赛提交的合理时间预期。

### 2.2 与其他求解器的对比

| 求解器 | 许可证 | SOS2 | 250K 变量典型耗时 | 适用场景 |
|--------|--------|------|------------------|---------|
| HiGHS | MIT | 原生 | 30--120 s | 竞赛提交（默认） |
| Gurobi | 商业（学术免费） | 否（需转为二进制） | 8--20 s | 内部基准对比 |
| COPT | 商业（中国） | 否（需转为二进制） | 5--15 s | 国内学术合作 |
| CBC | EPL | 否 | 180--600 s | 备选验证 |

项目架构保持求解器无关——`solve()` 函数中一行 `pyo.SolverFactory("appsi_highs")` 改为 `pyo.SolverFactory("gurobi")` 即可切换。Forge 模块的 MILP 求解器（Gurobi / COPT）通过 `pyproject.toml` 的 optional dependency group 隔离——不安装不影响核心 optimization/ 模块的运行。

### 2.3 热启动加速

运行 LP 的 30--120 秒耗时中有 60--70% 花费在单纯形法的初始可行基搜索阶段。ThermaNexus 的 `warmstart.py` 模块用一个 MLP（3 层，hidden=512）从需求向量预测活跃约束集，然后通过 `HiGHS.setBasis()` 注入初始基：

```
需求向量 → PCA 压缩 → MLP → active constraint set → HiGHS.setBasis() → 热启动单纯形
```

效果：全采暖季求解从 30--120 秒降至 10--40 秒（Sprint 5）。

---

## 3. 约束工厂注册模式（项目核心设计模式）

### 3.1 问题：如何管理 13 个独立约束模块？

传统做法是在模型构建函数中逐个调用 `add_capacity_constraints(model)`, `add_thermal_balance(model)` ……随着约束从 5 个增长到 13 个（再加 5 个分段线性化工具工厂和 3 个扩展约束），构建函数变成充满 if-else 分支的数百行代码——不可读、不可测、不可扩展。

ThermaNexus 的解决方案：**注册表 + 装饰器 + 显式激活集**。

### 3.2 注册表机制

`thermanexus/optimization/constraints/_registry.py`（约 25 行）：

```python
from collections.abc import Callable
from pyomo.environ import ConcreteModel

ConstraintFactory = Callable[[ConcreteModel, object, object], None]

CONSTRAINT_REGISTRY: dict[str, ConstraintFactory] = {}

def register(name: str):
    """装饰器：将约束工厂注册到全局注册表。"""
    def _decorator(fn: ConstraintFactory):
        if name in CONSTRAINT_REGISTRY:
            raise ValueError(f"Constraint factory {name!r} already registered")
        CONSTRAINT_REGISTRY[name] = fn
        return fn
    return _decorator

def dispatch(model, config, model_input, constraint_names: list[str]):
    """按名称列表依次调用已注册的工厂。"""
    for name in constraint_names:
        CONSTRAINT_REGISTRY[name](model, config, model_input)
```

每条约束工厂是 `constraints/` 目录下的独立文件，`@register("name")` 装饰即注册。

### 3.3 实例：热平衡约束（C2，25 行）

`thermanexus/optimization/constraints/_thermal_balance.py`：

```python
import pyomo.environ as pyo
from thermanexus.optimization.constraints._registry import register

@register("thermal_balance")
def add_thermal_balance(model, config, model_input) -> None:
    def _balance_rule(m, t, z):
        # 热源出力 + 储热放热 - 储热充电 + 管网净传输
        lhs = sum(m.x_out[t, i, z] for i in m.I)
        lhs += sum(m.x_discharge[t, s, z] - m.x_charge[t, s, z] for s in m.S)
        if hasattr(m, "x_transfer"):
            net = sum(m.x_transfer[t, zp, z] - m.x_transfer[t, z, zp]
                      for zp in m.Z if zp != z)
            lhs += net
        # 碳捕集寄生热（若启用）
        if hasattr(m, "capture_heat"):
            lhs -= m.capture_heat[t, z]
        # 建筑热动态（若启用舒适约束）
        if hasattr(m, "x_T_indoor"):
            lhs -= m.building_UA_MW_per_K[z] * (
                m.x_T_indoor[t, z] - m.T_setpoint_z[z])
            if (t + 1) in m.T:
                lhs -= m.building_C_MW_per_K_per_h[z] * (
                    m.x_T_indoor[t + 1, z] - m.x_T_indoor[t, z])
        return lhs == m.demand[t, z]

    model.thermal_balance = pyo.Constraint(model.T, model.Z, rule=_balance_rule)
```

关键特征：
- 一个函数 ~25 行，单一职责——热平衡，不含容量、不含爬坡。
- `hasattr` 门控——管网变量、碳捕集变量、建筑热动态变量只在相关模块激活时存在，约束自动适应。
- 每个工厂可独立单元测试——传入最小化 model 对象，验证约束 body 的值正确。

### 3.4 激活集：显式声明，非隐式发现

`thermanexus/optimization/constraints/__init__.py`：

```python
# 导入即注册——每个工厂模块在 import 时通过 @register 自动注册
import thermanexus.optimization.constraints._capacity          # C1
import thermanexus.optimization.constraints._thermal_balance   # C2
import thermanexus.optimization.constraints._storage           # C3
# ... 共 16 个 import（13 核心 + retrofit + carbon_capture + _piecewise）

from thermanexus.optimization.constraints._registry import (
    CONSTRAINT_REGISTRY, dispatch, register,
    INVESTMENT_CONSTRAINTS, OPERATION_CONSTRAINTS,
)
```

`INVESTMENT_CONSTRAINTS` 和 `OPERATION_CONSTRAINTS` 是模块级常量列表——模型构建器显式声明需要哪些约束：

```python
# 投资 LP：11 项，不含 comfort（C7）——投资阶段不建模室内温度动态
INVESTMENT_CONSTRAINTS = [
    "capacity", "thermal_balance", "storage_dynamics",
    "network", "ramp", "supply_temp", "tree",
    "siting", "electric_balance", "high_grade", "seasonal_storage",
]

# 运行 LP：12 项，增加了 comfort（C7）和 min_uptime（C14）
OPERATION_CONSTRAINTS = [
    "capacity", "thermal_balance", "storage_dynamics",
    "network", "ramp", "supply_temp", "comfort", "tree",
    "siting", "electric_balance", "high_grade", "min_uptime",
]
```

模型构建时一条 dispatch 调用：

```python
# investment.py
model = _build_base_model(config, model_input, INVESTMENT_CONSTRAINTS)
```

### 3.5 设计优势

**(a) 独立可测**。每个工厂是一个独立文件，可以构造最小化 Pyomo model 并单独验证约束语义。当前 128 个测试覆盖了全部约束工厂，覆盖率 100%。

**(b) 选择性激活**。投资 LP 排除了 C7（舒适约束）——投资阶段不关注逐时室内温度，仅关注容量可行性。运行 LP 包含 C7——全采暖季需验证室内温度保持在 18--22 度。MPC 使用同一套工厂，但输入不同的 `model_input`（48h 子切片）。零 if-else 分支。

**(c) 零侵入扩展**。新增约束工厂仅需：(1) 写一个新文件 `_new_constraint.py`，~25 行；(2) 在 `__init__.py` 中加一行 `import`；(3) 在需要的激活列表中添加名称。现有代码零改动。碳捕集（C9）和灵活性改造（retrofit）就是这样加入的——前者 60 行新代码 + 1 个 import，后者 50 行 + 1 个 import。

**(d) 文档即代码**。`INVESTMENT_CONSTRAINTS` 列表本身就是投资 LP 约束清单的文档。不需要额外维护"哪些约束在哪阶段激活"的对照表。

---

## 4. ONNX Runtime 推理链

### 4.1 神经网络在项目中的角色

ThermaNexus 有两个神经网络，分别服务时间闭环的最短时间尺度：

| 模型 | 架构 | 参数量 | 导出大小 (fp16) | 输入 | 输出 | 推理耗时 |
|------|------|--------|----------------|------|------|---------|
| TFT 负荷预测 | Temporal Fusion Transformer, 4 heads, hidden_dim=256 | ~5M | ~12.5 MB | 72h 历史 + 室外温度 + 时间特征 | 48h 分位数预测 (P10/P50/P90) | <50 ms |
| ResMLP 策略 | 5 residual blocks, hidden_dim=512 | ~1.3M | ~2.6 MB | 48h 负荷预测 + SOC + 室内温度 (dim ~80) | 调度动作 (dim ~30) | <15 ms |

两者的训练数据均由 LP 生成——LP 是永远正确的"教师模型"，神经网络学习其输入-输出映射以实现毫秒级推理。

### 4.2 全链路：训练到推理

```
[离线训练]
PyTorch 训练 → torch.onnx.export() → .onnx 文件
    TFT: 200 epochs, pinball loss, 训练数据来自 LP 求解 10,000 次随机初始状态
    ResMLP: 500 epochs, MSE + augmented Lagrangian

[线上推理]
ONNX Runtime Python (服务端)
    app.state.forecast_model = ort.InferenceSession("load_forecast.onnx")
    app.state.policy_model = ort.InferenceSession("mpc_policy.onnx")
    → CPU 推理，两模型合计 <100 ms

ONNX Runtime Web (浏览器端演示，可选)
    onnxruntime-web + WebGPU (优先) / wasm (降级)
    → 本地运行 MPC 回放，不依赖服务端
```

### 4.3 ONNX 模型加载

`orchestration/api/main.py` 在 FastAPI 启动时加载模型：

```python
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时加载 ONNX 模型——缺失不阻止启动（LP fallback 始终可用）
    app.state.forecast_session = None
    app.state.policy_session = None
    try:
        import onnxruntime as ort
        model_dir = os.environ.get("THERMANEXUS_MODEL_DIR", "./models/")
        forecast_path = os.path.join(model_dir, "load_forecast.onnx")
        policy_path = os.path.join(model_dir, "mpc_policy.onnx")
        if os.path.isfile(forecast_path):
            app.state.forecast_session = ort.InferenceSession(forecast_path)
        if os.path.isfile(policy_path):
            app.state.policy_session = ort.InferenceSession(policy_path)
    except ModuleNotFoundError:
        pass  # onnxruntime 未安装 → LP 降级运行
    yield
    # 关闭时释放
    del app.state.forecast_session
    del app.state.policy_session

app = FastAPI(title="ThermaNexus API", version="0.1.0", lifespan=lifespan)
```

### 4.4 推理代码示例

```python
import onnxruntime as ort
import numpy as np

# 加载模型
session = ort.InferenceSession("models/mpc_policy.onnx")

# 准备输入 (state: 48h 负荷预测 + 当前 SOC + 室内温度)
state = np.array([...], dtype=np.float32).reshape(1, -1)

# 推理
outputs = session.run(None, {"state": state})
dispatch_action = outputs[0]  # shape: (1, 8 sources × Z zones + storage)
```

### 4.5 MPC 的三层安全网

```
优先: ResMLP 策略推理 (<15 ms)
    ↓ 若策略违反物理约束
降级: Projection LP (~100 var, <5 ms)  → 投影到可行域
    ↓ 若 Projection LP 不可行
兜底: 全规模 48h LP (<0.5 s)  → 始终正确，有理论保证
```

LP fallback 保证系统在任何情况下都有正确调度输出——神经网络是加速器而非替代品。

---

## 5. Docker 开发与部署环境

### 5.1 拓扑架构

```
┌─────────────────────────────────────────────────┐
│  Nginx (反向代理, port 80)                       │
│    /          → frontend:3000                    │
│    /api/*     → backend:8002                     │
│    /health    → backend:8002/health              │
└────────────┬────────────────────────────────────┘
             │
    ┌────────┴────────┐
    │                  │
┌───┴──────────┐  ┌───┴──────────────┐
│ frontend     │  │ backend           │
│ Next.js 16   │  │ FastAPI + HiGHS   │
│ port 3000    │  │ + ONNX Runtime    │
│              │  │ port 8002         │
│ Volumes:     │  │ Volumes:          │
│  (none)      │  │  ./config/:ro     │
│              │  │  ./models/:ro     │
└──────────────┘  └──────────────────┘
```

### 5.2 启动命令

```bash
# 开发模式（推荐日常使用）
docker compose up

# 生产模式（后台运行）
docker compose up -d

# 健康检查
curl localhost:8002/health
# → {"status": "ok"}
```

### 5.3 环境变量

所有凭据通过环境变量注入——绝不写入代码或版本控制：

| 变量 | 用途 | 默认值 |
|------|------|--------|
| `THERMANEXUS_CONFIG_DIR` | 场景 JSON 目录 | `./config/` |
| `THERMANEXUS_MODEL_DIR` | ONNX 模型目录 | `./models/` |
| `LLM_API_KEY` | LLM API 密钥 | 空（不启用 LLM 协驾） |
| `LLM_API_BASE` | LLM API 地址 | 空 |
| `LLM_MODEL` | 默认 LLM 模型 | 空 |

### 5.4 卷挂载

- `config/` —— 只读，存放场景 JSON 文件和 `techno_economic.json`。挂载为只读防止运行时意外修改。
- `models/` —— 只读，存放 ONNX 模型文件（`load_forecast.onnx`, `mpc_policy.onnx`）。模型缺失不阻止启动——系统降级为纯 LP 模式。

### 5.5 硬件要求

| 组件 | 最低 | 推荐 |
|------|------|------|
| CPU 核心 | 4 | 8+ |
| RAM | 8 GB | 16+ GB |
| GPU | 不需要 | 训练时推荐：单卡 8+ GB VRAM |
| 磁盘 | 2 GB | 5 GB（含 Docker 镜像和日志） |

GPU 仅用于离线训练神经网络（PyTorch）。推理通过 ONNX Runtime CPU 执行，两模型合计 <100 ms——不需要 GPU。

---

## 6. 开发工作流

### 6.1 从零到运行（命令行）

```bash
# 1. 克隆仓库
git clone <repo-url> && cd CP-202611

# 2. 安装 Python 依赖（uv 自动创建虚拟环境）
uv sync
uv sync --group dev      # 包含 ruff, mypy, pytest

# 3. 安装前端依赖
cd frontend && pnpm install && cd ..

# 4. 验证环境
uv run pytest -v          # 应看到 128 tests passed
uv run ruff check thermanexus/ thermasim/ contracts/ orchestration/
uv run mypy --strict thermanexus/ thermasim/ contracts/ orchestration/
cd frontend && npx tsc --noEmit && cd ..

# 5. 放置场景 JSON（三预设已在仓库中）
ls config/
# default-001.json  small-city-clean-001.json  southern-new-build-001.json

# 6. 启动后端（唯一后端服务，orchestration :8002）
uv run uvicorn orchestration.api.main:app --reload
# → Uvicorn running on http://127.0.0.1:8002

# 7. 启动前端（第二个终端）
cd frontend && pnpm dev
# → Next.js running on http://localhost:3000

# 8. 在浏览器打开 http://localhost:3000
```
> **单后端架构**：orchestration (8002) 是唯一后端服务——优化求解（投资 LP、运行 LP、MPC 控制指令生成）与仿真响应（thermasim 以高保真物理模型 2R1C + 非线性水力推进状态并返回含传感器噪声的 `Observation`，形成异构仿真闭环验证）在同一进程内组合（零 HTTP）。thermasim 与 thermanexus 代码层零交叉依赖，通过 `contracts/` 共享 Pydantic 类型定义。前端 `lib/api.ts` 只连接这一服务：`/api/*` → orchestration。

### 6.2 一键全栈（Docker）

```bash
docker compose up
# 前端          → http://localhost:3000
# orchestration → http://localhost:8002 (唯一后端 :8002——优化 + 仿真)
# 健康检查: curl localhost:8002/health
```

### 6.3 日常开发检查清单

```bash
# Python 代码质量
uv run ruff check thermanexus/ thermasim/ contracts/ orchestration/
uv run mypy --strict thermanexus/ thermasim/ contracts/ orchestration/

# Python 测试 + 覆盖率
uv run pytest -v --cov=thermanexus --cov-report=term-missing

# TypeScript 类型检查
cd frontend && npx tsc --noEmit

# 生成 API 文档
uv run pdoc thermanexus/ thermasim/ contracts/ -o docs/api/
```

### 6.4 CI 流水线

合并请求必须通过四道门禁（全部通过后方可 merge）：

```
ruff check → mypy --strict → pytest --cov-fail-under=80 → tsc --noEmit
```

每道门禁的配置位于：
- ruff: `pyproject.toml` `[tool.ruff]` 段——选择 E/F/I/N/UP/B/SIM/C4 规则
- mypy: `pyproject.toml` `[tool.mypy]` 段——`strict = true`
- pytest: `pyproject.toml` `[tool.pytest.ini_options]` 段——`--cov-fail-under=80`
- tsc: `frontend/tsconfig.json`——`strict: true`, `noUncheckedIndexedAccess: true`

---

## 7. Python 包管理：uv

### 7.1 uv 简介

uv 是 Astral 开发的 Python 包管理器（Rust 实现），替代 pip + virtualenv + poetry 的组合。ThermaNexus 使用 uv 管理所有 Python 依赖。

### 7.2 日常命令

```bash
uv sync                        # 安装 pyproject.toml 声明的所有依赖，创建/更新虚拟环境
uv sync --group dev            # 包含 dev 工具（ruff, mypy, pytest, pdoc）
uv run <command>               # 在项目虚拟环境中执行命令
uv add <package>               # 添加新依赖并更新 pyproject.toml 和 uv.lock
uv remove <package>            # 移除依赖
uv lock --upgrade-package <p>  # 更新单个包到最新兼容版本
```

不需要手动 `source .venv/bin/activate`——`uv run` 自动使用项目虚拟环境。

### 7.3 依赖分组

```toml
[project]
name = "thermanexus"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.137.2",
    "highspy>=1.14.0",       # HiGHS Python 接口
    "onnxruntime>=1.27.0",
    "pyomo>=6.10.1",
    "numpy>=1.26",
    "pydantic>=2",
    # ...
]

[dependency-groups]
dev = [
    "pytest>=8",
    "ruff>=0.11",
    "mypy>=1.14",
    # ...
]
```

核心依赖（`dependencies`）是运行 ThermaNexus API 所需的最小集合——每个用户 `uv sync` 即可获得。开发依赖（`dev` group）仅开发者需要。

### 7.4 Optional dependency group

Forge 模块的 MILP 求解器（Gurobi / COPT）通过 optional dependency group 隔离——不安装不影响核心 optimization/ 的运行。评审方只需 `uv sync` 即可复现所有 LP 结果。

---

## 8. 前端工具链

### 8.1 pnpm 包管理

pnpm 是高效的 Node.js 包管理器——通过硬链接共享磁盘上的包副本，安装速度快且节省磁盘空间。

```bash
cd frontend
pnpm install        # 安装依赖
pnpm dev            # 启动 Next.js 开发服务器（热重载）
pnpm build          # 生产构建
pnpm start          # 生产运行
```

### 8.2 Next.js 16 App Router

文件即路由——`app/` 目录下的 `page.tsx` 自动映射为 URL 路径：

```
app/
  page.tsx           → /
  scenario/page.tsx  → /scenario
  optimize/page.tsx  → /optimize
  dashboard/page.tsx → /dashboard
  mpc/page.tsx       → /mpc
```

### 8.3 TypeScript 严格模式

`frontend/tsconfig.json` 启用了：
- `strict: true` —— 所有严格检查
- `noUncheckedIndexedAccess: true` —— 数组和对象索引访问必须处理 undefined
- `noUnusedLocals: true` —— 未使用变量报错

类型定义在 `frontend/types/scenario.ts`，与后端的 Pydantic models（`orchestration/api/schemas.py`）手动保持同步。命名约定：Python `snake_case` 映射为 TypeScript `camelCase`。

### 8.4 前端技术栈一览

| 库 | 用途 |
|----|------|
| React 19 | UI 框架 |
| Next.js 16 App Router | 全页面路由 + SSR |
| Recharts 3 | 声明式图表（Bar, Area, Line, Pie, Scatter） |
| Cytoscape.js 3 | 管网图编辑——拖拽节点 + 边编辑 |
| MapLibre GL JS | GIS 底图（BSD 协议，无 API key 要求） |
| ONNX Runtime Web | 浏览器端 NN 推理（WebGPU / wasm） |
| Tailwind CSS 4 | 原子化样式 |

### 8.5 关键架构规则

组件不直接获取数据——所有 HTTP 通信走 `lib/api.ts`：

```typescript
// 正确：Page 通过 lib/api.ts 获取数据，通过 props 传给组件
import { runOptimize } from "@/lib/api";

export default function OptimizePage() {
  const [result, setResult] = useState<OptimizeResult | null>(null);
  const handleRun = async () => {
    const data = await runOptimize("default-001");
    setResult(data);
  };
  return result && <CapacityChart data={result} />;
}

// 错误：组件内部直接 fetch
function CapacityChart() {
  const data = await fetch("/api/optimize");  // ❌ 组件不自己 fetch
}
```

NetworkEditor 和 FlowAnimation 仅通过共享 page state 通信，不直接互相引用。

### 8.1 延伸阅读——相关推导

- [`热启动学习上界`](../derivations/algorithm/05-warmstart-learning-bound.md) —— 热启动 MLP 的理论加速比与训练数据需求

---

## 9. 习题

**Q1** 编写一个最小 Pyomo LP，求解 2 热源 1 区域的 24 小时热调度问题：
- 热源 A：容量 150 MW，运行成本 120 CNY/MWh
- 热源 B：容量 60 MW，运行成本 80 CNY/MWh
- 热需求：每小时 100--180 MW（你自己定义逐时值）
- 要求输出最优调度方案和总成本。

**参考框架**：见第 1.2 节的最小工作示例。

**Q2** 以下哪条命令检查 Python 类型安全？

A. `uv run ruff check`
B. `uv run mypy --strict thermanexus/`
C. `uv run pytest -v`
D. `npx tsc --noEmit`

**Q3** 启动项目全栈的 Docker 命令是什么？

**Q4** 给定一个 ONNX 模型文件 `models/mpc_policy.onnx`，写出加载并运行推理的 Python 代码。假设输入是一个 shape 为 `(1, 80)` 的 float32 NumPy 数组。

**Q5** 项目中有 13 个约束工厂。如果要新增第 14 个约束（比如"电网交换上限约束"），需要改动哪些文件？每个文件改动量多大？

**Q6** `pyproject.toml` 中 `dependencies` 和 `[dependency-groups].dev` 的区别是什么？评审方复现项目时需要安装 dev 依赖吗？

**Q7** HiGHS 求解器相比 Gurobi 的核心优势是什么（对挑战杯提交而言）？项目如何保证求解器的可替换性？

---

**参考答案**：

Q2: B (`mypy` 是 Python 类型检查器；ruff 是 linter；pytest 是测试框架；tsc 检查 TypeScript)。

Q3: `docker compose up`。前端在 `localhost:3000`，后端在 `localhost:8002`。

Q4:
```python
import onnxruntime as ort
import numpy as np

session = ort.InferenceSession("models/mpc_policy.onnx")
state = np.random.randn(1, 80).astype(np.float32)
outputs = session.run(None, {"state": state})
action = outputs[0]
```

Q5: 三处改动：(a) 新建 `constraints/_grid_limit.py`，~25 行，定义 `@register("grid_limit")` 工厂函数；(b) `constraints/__init__.py` 加一行 `import thermanexus.optimization.constraints._grid_limit`；(c) 需要该约束的激活列表（`INVESTMENT_CONSTRAINTS` 或 `OPERATION_CONSTRAINTS`）中添加 `"grid_limit"`。现有代码零改动。

Q6: `dependencies` 是运行 ThermaNexus API 所需的最小依赖（Pyomo, HiGHS, ONNX Runtime, FastAPI）。`dev` group 是开发工具（ruff, mypy, pytest, pdoc）。评审方只需 `uv sync`（不装 dev），即可运行所有优化计算。"复现"指运行 `uv run uvicorn orchestration.api.main:app` 并通过浏览器操作——不需要 lint/type-check/test 工具。

Q7: HiGHS 是 MIT 开源（零许可证费用），评审方在任何机器上可直接安装运行，无需商业 license。Gurobi 虽更快（2--5 倍），但竞赛提交的评审方能获取 Gurobi 学术许可不能假定。项目通过一行 `pyo.SolverFactory("appsi_highs")` → `pyo.SolverFactory("gurobi")` 切换求解器，模型代码不变。Forge 模块的 MILP 用 optional dependency group 隔离——不安装 Gurobi 不影响核心 LP 运行。
