# CLAUDE.md — thermanexus/control/

MPC 控制 + 神经网络训练包。本文件是 agent 开发 control/ 模块时的唯一上下文入口。

## 依赖规则

```
control/ 只依赖:
  - config/          (Pydantic models + ModelInput dataclass)
  - physics/         (只调 public API: Building1R1C——状态更新)
  - optimization/    (_build_base_model() + ModelInput 48h 子切片 —— LP fallback;
                      不调 pareto/retrofit/benchmarks)
  - PyTorch          (训练 only)
  - ONNX Runtime     (推理 only)
  - NumPy

control/ 禁止导入:
  - data/            (训练数据由 train.py 内部生成或调用方注入)
  - api/ 或 frontend/
```

## 外部依赖清单

control/ 从 thermanexus 内部包 import 的确切符号：

| 导入符号 | 来源模块 | 用途 |
|---------|---------|------|
| `Config` | `contracts` | 顶层配置——MPCController 构造, train_tft, train_mpc_policy |
| `ModelInput` | `contracts` | 数据注入——mpc.py 48h 子切片 |
| `Building1R1C` | `thermanexus.physics.building` | 1R1C 模型——_update_building_state（室内温度响应） |
| `_build_base_model` | `thermanexus.optimization._base_model` | 通用 LP 框架——mpc.py LP mode |
| `build_operation_model` | `thermanexus.optimization.operation` | 运行 LP——mpc.py LP fallback |
| `SolveResult` | `thermanexus.optimization.solver` | 求解结果——train.py 训练数据收集 |
| `solve` | `thermanexus.optimization.solver` | LP 求解——mpc.py LP mode, train_tft, train_mpc_policy |
| `OPERATION_CONSTRAINTS` | `thermanexus.optimization.constraints` | 约束激活集——mpc.py LP 构建 |
| `torch.nn, torch.optim` | `torch` | 神经网络训练——forecast.py train_tft, train.py train_mpc_policy |
| `ort.InferenceSession` | `onnxruntime` | ONNX 推理——forecast.py, train.py |
| `numpy.ndarray` | `numpy` | 数值数组——所有模块 |

## 公开接口

control/ 对外导出的符号：

| 导出符号 | 来源模块 | 消费方 |
|---------|---------|--------|
| `MPCController` | `thermanexus.control.mpc` | orchestration/api/routes/mpc.py |
| `MPCState` (dataclass) | `thermanexus.control.mpc` | api/, scripts/ |
| `MPCStepResult` (dataclass) | `thermanexus.control.mpc` | api/ |
| `LoadForecasterTFT` | `thermanexus.control.forecast` | mpc.py（NN mode） |
| `QuantileForecast` (dataclass) | `thermanexus.control.forecast` | mpc.py |
| `train_tft(config, output_path, epochs)` | `thermanexus.control.forecast` | scripts/（离线训练） |
| `MPCPolicy` | `thermanexus.control.train` | mpc.py（NN mode） |
| `train_mpc_policy(config, n_samples, output_path, epochs)` | `thermanexus.control.train` | scripts/（离线训练） |
| `project_to_feasible(dispatch_raw, state, config, input) → dict` | `thermanexus.control.projection` | mpc.py, train.py, benchmarks.py |

**ONNX 模型文件**（运行时加载，非 Python import）：
| 文件 | 用途 | 加载方 |
|------|------|--------|
| `models/load_forecast.onnx` (~12.5 MB, fp16) | TFT 负荷预测 | mpc.py, orchestration/api/main.py（startup） |
| `models/mpc_policy.onnx` (~2.6 MB, fp16) | ResMLP 策略网络 | mpc.py, orchestration/api/main.py（startup） |

## 模块职责与实现状态

| 模块 | 职责 | 状态 | 关键推导 |
|------|------|------|---------|
| `mpc.py` | MPCController——滚动时域、状态估计、LP/NN 双模式 | ✅ Sprint 4 | algorithm/09 |
| `forecast.py` | LoadForecasterTFT——72h→48h 需求预测 + ONNX 导出 (~5M) | ✅ Sprint 4 | F1, NN spec |
| `train.py` | MPCPolicy ResMLP——训练数据生成 + 训练 + ONNX 导出 (~1.3M) | ✅ Sprint 4 | NN spec |
| `projection.py` | Projection LP——NN 输出投影至可行域 (~100 var, <5ms) | ✅ Sprint 4 | algorithm/17 |
| `__init__.py` | 包公开接口导出 | ✅ Sprint 4 | — |

## 架构

```
MPC 推理链（每 1h 控制周期，server-side）:

state + weather
  → LoadForecasterTFT (ONNX)    → 48h demand (P10/P50/P90)
  → MPCPolicy ResMLP (ONNX)     → 1h dispatch
  → Projection LP (~100 var)    → enforce constraints (projection.py)
  → 执行 1h → 观测实际状态 → 下一周期

LP fallback（NN 不可用时）:
state + weather
  → 48h ModelInput 子切片（from contracts import ModelInput）
  → _build_base_model() → solve() → 1h dispatch
```

ModelInput 从 `contracts` import——与 optimization/ 共享同一数据注入接口。

## 实现规范

### mpc.py

```python
class MPCController:
    """MPC 滚动时域控制器。

    Modes:
    - "lp": 每个控制周期构建 48h LP + solve（~0.5s，永远正确）
    - "nn": TFT + ResMLP + Projection LP（~15ms，需预训练模型）
    """

    def __init__(
        self,
        config: Config,
        mode: Literal["lp", "nn"] = "lp",
        forecast_model_path: str | None = None,
        policy_model_path: str | None = None,
        capacities: dict[str, dict[str, float]] | None = None,
    ) -> None: ...

    def step(
        self,
        state: MPCState,
        t: int,
        model_input: ModelInput | None = None,
        weather: list[float] | None = None,
    ) -> MPCStepResult:
        """单步控制。

        Args:
            state: MPCState(T_indoor, soc, T_out_recent)
            t: 当前时间步索引
            model_input: 48h ModelInput 子切片（LP mode 必需）
            weather: 未来 72h 气温预报（NN mode 使用）

        Returns:
            MPCStepResult(dispatch, T_indoor_pred, soc_pred)
        """
        ...

    def run_simulation(
        self,
        initial_state: MPCState,
        n_steps: int,
        model_inputs: list[ModelInput],
    ) -> list[MPCStepResult]:
        """闭环仿真。返回 trajectory，每元素为 step() 输出。"""
        ...

    # Internal
    def _estimate_state(self, measurements: dict) -> dict: ...
    def _build_mpc_lp(self, state: dict, horizon: int = 48) -> ConcreteModel: ...
    def _projection_lp(self, nn_dispatch: dict, state: dict) -> dict: ...
```

**关键约定**：
- `step()` 返回 typed ``MPCStepResult``（可序列化——dispatch 是 JSON-safe dict）
- `capacities` 构造参数（0.1.42+）：投资解容量 `{src: {zone: MW}}` 经 `_mpc_capacities` 注入 `fix_capacities`。2026-08-14 P0：capacities 注入时未投资源（不在 capacities 内）→ 容量 0（1e9 无界让免费源吃制冷平衡的实证修复）；capacities 里有但 zone 缺失 → 该 zone 保持 1e9；capacities=None（无投资解路径）→ 全 1e9 向后兼容 + unmatched 源 logger 告警
- `run_simulation()` 记录全程 T_in——contract test 验证 T_in ∈ [18, 22]°C
- LP fallback 不依赖 ONNX——无模型文件时自动回退
- 状态维度与 `forecast.py` 和 `train.py` 协调（模块边界见 [docs/MODULE-BOUNDARIES.md](../../docs/MODULE-BOUNDARIES.md)）

### forecast.py

```python
class LoadForecasterTFT:
    """Temporal Fusion Transformer 负荷预测器。

    Architecture: 4 attention heads, 4 layers, hidden_dim=256, LSTM encoder hidden=256
    Input:  past 72h load + T_out + time features (hour, weekday, holiday)
    Output: next 48h quantile forecast (P10, P50, P90)
    """

    def __init__(self, onnx_path: str) -> None: ...
    def predict(self, past_load: list[float], past_temp: list[float], features: dict) -> dict:
        """返回 {"P10": list[float], "P50": list[float], "P90": list[float]}，长度各 = 48"""
        ...

def train_tft(config: Config, output_path: str, epochs: int = 200) -> None:
    """离线训练 TFT。训练数据：operation LP 全季节完美调度 + 噪声注入。
    导出 ONNX fp16 → output_path。
    """
    ...
```

### train.py

```python
class MPCPolicy:
    """ResMLP MPC 策略网络。

    Architecture: 5 residual blocks, hidden_dim=512, LayerNorm, GELU
    Input:  48h load forecast + current SOC + T_in + time features (state dim ~80)
    Output: dispatch for 8 sources × Z zones + storage charge/discharge (action dim ~30)
    """

    def __init__(self, onnx_path: str) -> None: ...
    def predict(self, state: dict) -> dict:
        """状态 → 调度动作 dict"""
        ...

def train_mpc_policy(
    config: Config,
    n_samples: int = 10000,
    output_path: str,
    epochs: int = 500,
) -> None:
    """离线训练 MPC 策略网络。

    1. 运行 MPC LP ~n_samples 次，收集 (state, optimal_action) 对
    2. 训练 ResMLP：MSE + augmented Lagrangian 约束违反惩罚
    3. 导出 ONNX fp16 → output_path
    """
    ...
```

### projection.py

```python
def project_to_feasible(
    dispatch_raw: dict[str, dict[str, float]],
    state: MPCState,
    config: Config,
    input: ModelInput,                            # 48h 子切片
) -> dict[str, dict[str, float]]:
    """将 NN 输出投影至可行域。

    构建微型 Pyomo LP（~100 var：紧邻 NN 输出的 slack 变量）：
    - 最小化 |dispatch − dispatch_raw|₂
    - s.t. C2 热平衡 + C3 储热动态 + C7 舒适约束
    - HiGHS 求解 <5ms

    独立函数——可被 mpc.py、train.py、benchmarks.py 复用。
    推导 17 已形式化——投影存在且唯一。
    """
```

## ONNX 导出规范

- 输入/输出 tensor 名必须与 `mpc.py` 的 `ort.InferenceSession` 调用一致
- 导出前 `model.eval()` + `torch.no_grad()`
- 动态 batch dimension：`dynamic_axes={"input": {0: "batch"}, "output": {0: "batch"}}`
- 精度：fp16（`export_onnx(..., dtype=torch.float16)`）
- 模型文件路径：`models/load_forecast.onnx`, `models/mpc_policy.onnx`

## Contract Test 规范

| 模块 | 测试文件 | 最低覆盖 | 关键断言 |
|------|---------|---------|---------|
| mpc | `tests/test_mpc.py` | 80% | run_simulation T_in ∈ [18,22]°C、LP vs NN gap < 5% |
| forecast | `tests/test_forecast.py` | 80% | predict 输出长度 = 48、P10 ≤ P50 ≤ P90 |
| train | `tests/test_train.py` | 80% | ONNX 可加载、输出 shape 正确 |

Contract test 不需要真实 ONNX 文件——可以用随机输入 + LP fallback 测 MPC loop 的闭环行为。

## 数值稳定性

- NN 输入归一化到 [0,1]（训练时的 mean/std 存入模型 metadata）
- Projection LP 的约束是物理硬约束（热平衡、SOC 界、ramp 界）——NN 输出不满足时 LP 调整
- SOC 不得 < 0 或 > 1——Projection LP 保证
- 数值溢出时 fallback 到 LP mode

## 上下文引用

- 全局约定 → [CLAUDE.md](../../CLAUDE.md)（Layer 0）
- 设计规格 → [docs/superpowers/specs/2026-06-19-control-design.md](../../docs/superpowers/specs/2026-06-19-control-design.md)
- 实现计划 → [docs/archived/plans/2026-06-19-control-plan.md](../../docs/archived/plans/2026-06-19-control-plan.md)
- 接口契约 → [docs/archived/interface-contracts.md](../../docs/archived/interface-contracts.md) §5
- NN 架构 spec → CLAUDE.md `### Two neural networks`
- ModelInput 定义 → `thermanexus/config/model_input.py`
- MPC 推导 → [algorithm/09](../../docs/derivations/algorithm/09-mpc-recursive-feasibility.md), [algorithm/17](../../docs/derivations/algorithm/17-projection-lp-feasibility.md)
