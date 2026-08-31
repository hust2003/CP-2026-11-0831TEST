# 气象预报输入抽象：WeatherForecastProvider（Oracle/NWP 双实现 + TFT 未来气温接入）

> Status: **Design（待实现）** · Date: 2026-08-11 · 上游：MPC 闭环现状（2026-08-06-orchestration-top-level-design、2026-08-10-mpc-cooling-window）

## 1. 背景与目标

MPC 闭环当前的气象数据**全部来自典型年已知数据（完美预见）**，三条路径各取各的：

| 消费点 | 现状来源 |
|---|---|
| LP 模式 48h 热平衡（C2） | `ModelInput.T_ambient` 48h 切片（已知全季时序） |
| NN 模式 `weather` 参数（`_step_nn`） | `model_inputs[t].T_ambient[:horizon]`（closed_loop.py:124，同样已知数据） |
| thermasim 仿真驱动 | `weather_profile`（72h 预热 + 窗口，已知数据） |

真实部署中，未来气温来自**外部 NWP（数值天气预报）服务**，是 MPC 的扰动预报输入——与"负荷预测"是两回事：气象预报是外部数据源（像 composer 注入的气象），不是项目内算法。当前代码缺这一抽象层：TFT 的 decoder 甚至把未来气温填零（forecast.py:218 `temp_C: np.zeros(...)`），负荷预测完全没利用"寒潮要来"这种未来信息。

本批目标：

1. **契约类型**：`contracts/weather.py` 定义 `WeatherForecast`——未来 N 小时气温序列 + 来源标注，纯 Pydantic 零依赖，thermanexus/orchestration 共享。
2. **协议抽象**：`orchestration/core/weather.py` 定义 `WeatherForecastProvider` 协议（async fetch，零 HTTP）——仿 `SimulatorBackend` 协议注入模式（closed_loop.py:37）。
3. **双实现**：`orchestration/backends/weather.py`——`OracleForecastProvider`（典型年切片，零 HTTP，默认） + `BiasedForecastProvider`（Oracle + 偏差注入，模拟 NWP，演示/测试用）。真实 httpx NWP 客户端 P2 延后（api/ 层，本期零新增 HTTP 依赖）。
4. **闭环接入**：`run_mpc_closed_loop_pipeline` / `run_mpc_closed_loop` 增加可注入 `weather_forecaster` 参数，NN 模式 `weather` 来源替换为 provider 输出——**默认 Oracle 行为与现状完全等价**（同一全季天气、同一窗口切片）。
5. **TFT 未来气温接入**：训练侧 `temp_C` 移入 `time_varying_known_reals`（decoder 训练即见真值），推理侧 decoder `temp_C` 填预报值——**ONNX 模型接口不变**（encoder_cont/decoder_cont 维度不变，仅填值从零变预报），需重训并替换 `models/load_forecast.onnx`。

赛题叙事落点：气象预报接入 = 平台从"静态典型年规划"走向"运营期动态调度"的方法学证据（MPC 不再是完美预见仿真，而是消费外部预报的实时控制）。

## 2. 范围边界（明确不做）

- **thermasim 仿真仍用已知 `weather_profile`**——仿真正确性验证要求控制变量成立（评审决策），预报不进入仿真驱动。
- **LP 模式 `ModelInput.T_ambient` 不变**——完美预见用于验证控制正确性（oracle 语义），不换成预报。
- **真实 NWP HTTP 客户端（httpx）P2 延后**——api/ 层新增（依赖规则 "FastAPI/uvicorn 仅 api/ 层"），本期零新增 HTTP 依赖、零规则改动；`BiasedForecastProvider` 提供可演示的模拟形态。
- **不确定度建模（P10/P90 场景、随机规划）不做**——`WeatherForecast` 预留 `source` 字段，误差场景是后续独立专题。
- **`ModelInput` 结构不变；ONNX 模型接口不变**——TFT 改动只动训练数据声明（known/unknown reals 分组）与推理填值，x_reals 集合、张量维度、导出接口全部不变。
- **错位 bug 已完成**：`_step_nn` 的 `weather[t % len]` 与 solar 2D 索引已修复（2026-08-11 提交 c22e1d9，hour-0 口径）——本批不再涉及，仅 provider 接线；`closed_loop.py:118-123` 与 `mpc.py` 中过时的"未修"TODO 注释需同步更新为已修复状态（plan 纳入）。

## 3. 契约层：`contracts/weather.py`

```python
class WeatherForecast(BaseModel):
    """Future hourly weather forecast (NWP or oracle) consumed by MPC/TFT.

    ``horizon_start`` is the season-relative hour index (absolute clock,
    aligned with ModelInput timeline); ``T_ambient`` is the forecast for
    hours [horizon_start, horizon_start + len(T_ambient)).
    """

    horizon_start: int = Field(description="Season hour index of forecast start [h]")
    T_ambient: list[float] = Field(
        alias="TAmbient", description="Hourly outdoor dry-bulb temperature forecast [°C]"
    )
    GHI: list[float] = Field(default_factory=list, description="Forecast GHI [W/m²], optional")
    wind_speed: list[float] = Field(default_factory=list, description="Forecast wind speed [m/s], optional")
    source: Literal["nwp", "oracle", "synthetic"] = "oracle"

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
```

要点：

- **显式 alias**：`T_ambient → TAmbient` 显式覆盖（boundary.py:24 同款注释先例——to_camel 会把 T_ambient 错误小写成 tAmbient）。
- `source` 默认 `"oracle"`（默认实现语义诚实标注来源）。
- 与 `WeatherProfile`（boundary.py:17，已知全量）区分：WeatherProfile = 历史/已知数据形态；WeatherForecast = 未来窗口预报形态。**不合并**——两语义、两消费面（仿真 vs 控制）。
- 导出：`contracts/__init__.py` **两处**——顶层 import（`from contracts.weather import WeatherForecast`）+ `__all__` 增加（现行导出模式，boundary.py 先例）；`contracts/CLAUDE.md` 模块表增加 `weather.py` 行。

## 4. 协议与实现：orchestration

### 4.1 协议 `orchestration/core/weather.py`

```python
class WeatherForecastProvider(Protocol):
    """未来气象预报源——闭环注入点，零 HTTP（仿 SimulatorBackend，closed_loop.py:26）。"""

    async def fetch(
        self, *, city: str, scenario_id: str, t: int, horizon: int
    ) -> WeatherForecast: ...
```

- `t` = 季节小时索引（预报起点），`horizon` = 预报小时数（闭环传 48/窗口长度）。
- `city`/`scenario_id` 上下文：NWP 按城市查坐标，oracle 按场景取数据（默认实现可忽略）。
- 依赖方向：core → contracts（WeatherForecast），零 HTTP，零其他包。

### 4.2 实现 `orchestration/backends/weather.py`

```python
class OracleForecastProvider:
    """从全季已知天气按 t 切片未来 horizon 小时的预报（完美预见）。"""

    def __init__(self, weather: WeatherData) -> None: ...   # 全季天气注入

    async def fetch(self, *, city, scenario_id, t, horizon) -> WeatherForecast:
        # T_ambient = weather.T_out[t:t+horizon]（长度不足 → ValueError 显式失败）
        # source = "oracle"
```

```python
class BiasedForecastProvider:
    """模拟 NWP：Oracle 基础上加高斯偏差（演示/测试用，零 HTTP）。

    构造参数：bias_std_C（默认 1.0）——偏差幅度可配置；
    source = "nwp"——标注模拟形态。
    """

    def __init__(self, oracle: OracleForecastProvider, *, bias_std_C: float = 1.0,
                 seed: int | None = None) -> None: ...

    async def fetch(self, ...) -> WeatherForecast:
        # T_ambient = oracle 值 + rng.normal(0, bias_std_C, horizon)
```

**越界语义**：`t + horizon > len(weather.T_out)` → `raise ValueError`（显式失败，不截断）——闭环窗口在装配阶段已封顶（`n_steps_capped`，assemble.py），正常路径永不越界；越界 = 装配 bug，静默截断会掩盖。

### 4.3 真实 NWP（P2 延后，仅占位声明）

`orchestration/api/providers/weather.py`：`NWPForecastProvider`（httpx 调外部气象 API，api 层构建后注入 planning）。本期**不写代码**，spec 记录落位即可。

## 5. 闭环接入

### 5.1 `core/closed_loop.py::run_mpc_closed_loop`

- 签名增加 `weather_forecaster: WeatherForecastProvider | None = None`。
- `None` → 内部构建 `OracleForecastProvider(全季天气)`——**默认行为与现状逐字节等价**（同一来源、同一切片，closed_loop.py:124 的 `model_inputs[t].T_ambient[:horizon]` 与 Oracle 切片同源同值）。
- 循环内 NN 模式传参：`weather = (await weather_forecaster.fetch(city, scenario_id, t, horizon)).T_ambient`（async 先行 await，再进 `asyncio.to_thread(controller.step, ...)`——与 LP 求解线程池交替的既有模式一致）。
- **错位修复已完成（c22e1d9，hour-0 口径）**——本批仅接线；顺手同步 `closed_loop.py:118-123` 过时 TODO 注释（改为已修复）。

### 5.2 `core/planning.py::run_mpc_closed_loop_pipeline`

- 透传 `weather_forecaster` 参数（默认 None）→ 闭环。

### 5.3 接线（api 层）

`api/routes/mpc.py` 保持现状（不显式传 → 默认 Oracle）。`BiasedForecastProvider` 在测试/演示脚本中显式注入（scripts/ 或测试）。P2 真实 NWP 时由 api 路由构建 NWP 实现注入。

## 6. TFT 未来气温接入（`thermanexus/control/forecast.py`）

### 6.1 训练侧

`_build_tft_dataset`（forecast.py:340）：`temp_C` 从 `time_varying_unknown_reals` 移入 `time_varying_known_reals`（气象预报精度足够高、按已知量建模，与 hour_sin 同级）。合成数据生成器已有 `temp` 列（forecast.py:318）✓ 零新增数据。

### 6.2 推理侧

`LoadForecasterTFT.predict` 签名增加 `future_temp: np.ndarray | None = None`（未来 horizon 小时预报 [°C]）：

- `None` → 填零（旧行为，向后兼容 dummy 模型路径）；
- 提供 → decoder_feats["temp_C"] = future_temp（forecast.py:218 填零处替换）。

`_step_nn`（mpc.py）从 `weather` 参数取 `future_temp` 传入。

**现状注记（审查 2026-08-12 确认）**：`_step_nn` 中 `_forecast = forecaster.predict(...)`（mpc.py:541）的结果**当前是死变量**——ResMLP 只消费 `nn_state={T_indoor, soc, T_out_recent}`（mpc.py:549-554），TFT 预报输出未接线进策略网络。本批只做 decoder 填值正确性（预测链路语义正确），TFT 输出真正进 ResMLP 属后续独立专题（spec 范围外，须在 plan 注明避免误读）。

### 6.3 重训与模型替换

- ONNX 接口不变（encoder_cont/decoder_cont 维度、x_reals 集合均不变——仅 known/unknown 分组变化改变训练分布）。
- 重训命令：`uv run python -c "from thermanexus.control.forecast import train_tft; train_tft(None, None, 'models/load_forecast.onnx')"`（epochs 取 `data/config/training.yaml` 的 `tft.max_epochs`）。
- **调度纪律**：全量训练走 SLURM（scripts/ 新增或复用训练 sbatch）；仅链路验证可直跑 epochs=1。
- `models/*.onnx` 是 **gitignored 构建产物**（.gitignore:18），非 Git LFS 跟踪——替换即重训落盘，无需 LFS 提交。

## 7. 测试矩阵

| 层 | 测试文件 | 关键断言 |
|---|---|---|
| contracts | `tests/test_weather_forecast.py`（**新建**——根 tests/ 已有 `test_weather.py`，避免重名） | WeatherForecast camelCase 序列化（TAmbient）、默认 source=oracle、GHI 默认空列表 |
| backends | `orchestration/tests/test_weather_providers.py` | Oracle 切片长度/值与 weather 源一致；越界 ValueError；Biased 偏差均值≈0、std≈bias_std_C、source="nwp"、种子确定性 |
| closed_loop | `orchestration/tests/test_closed_loop.py`（扩展） | FakeProvider 注入：NN 模式 weather 传参 = fake 返回值；默认 None → Oracle 行为与现状等价（现有闭环测试回归通过） |
| forecast | `tests/test_forecast.py`（扩展） | predict(future_temp=...) 时 decoder 特征含预报值（dummy ONNX 断言特征组装，不依赖真实模型） |

回归红线：现有闭环/MPC/forecast 测试全绿；`run_mpc_closed_loop_pipeline` 无 provider 参数时输出与现状一致。

## 8. 文档同步清单

- `contracts/CLAUDE.md`：模块表 + `weather.py` 行
- `orchestration/CLAUDE.md`：模块表（core/weather.py、backends/weather.py）+ 关键约定（provider 注入）；backends 段职责描述由"SimulatorBackend 实现"扩展为"后端实现（仿真引擎/预报源）"
- 根 `CLAUDE.md`：control 段一句（TFT 未来气温输入）；不动更多

## 9. 版本与提交

- bump：`pyproject.toml` + `frontend/package.json` → **0.1.44**（项目惯例 0.1.x 逐级递增；0.1.43 已发布，功能级变化升 0.1.44）
- 提交粒度：按 plan 任务逐个 Conventional Commits（feat: weather forecast provider abstraction / feat: TFT future temperature input）
