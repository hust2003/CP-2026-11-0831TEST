# 后端 API

> 拆分自 [architecture-overall.md](../architecture-overall.md)
> **2026-08 更新**：orchestration 重构后后端为 **orchestration/api/**（唯一服务 :8002）。
> 本文 §5 的薄壳设计模式仍适用；**当前端点表/模块清单以
> [orchestration/CLAUDE.md](../../../orchestration/CLAUDE.md) 与
> [MODULE-BOUNDARIES.md §8](../../MODULE-BOUNDARIES.md) 为准**。
## 5. 后端架构 (orchestration/api/)

`orchestration/api/` 是薄 HTTP 层——零业务逻辑, 所有计算委托 `orchestration/core/` + `thermanexus/` + `thermasim/`（进程内）。

### 5.1 FastAPI 应用

```python
# orchestration/api/main.py — 应用入口
app = FastAPI(title="ThermaNexus Orchestration API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"])

# 启动时加载 ONNX 模型
@app.on_event("startup")
async def load_models():
    app.state.forecast_model = ort.InferenceSession("models/load_forecast.onnx")
    app.state.policy_model = ort.InferenceSession("models/mpc_policy.onnx")

# 关闭时释放
@app.on_event("shutdown")
async def unload_models(): ...
```

### 5.2 路由设计

| 方法 | 路径 | 请求体 | 响应体 | 所在模块 |
|------|------|--------|--------|---------|
| `GET` | `/health` | — | `{"status": "ok"}` | `main.py` |
| `GET` | `/scenario` | — | `list[ScenarioMeta]` | `routes/scenario.py` |
| `POST` | `/scenario` | `ScenarioModel` (JSON or YAML) | `{"id": str}` | `routes/scenario.py` |
| `GET` | `/scenario/{id}` | — | `ScenarioModel` (JSON) | `routes/scenario.py` |
| `GET` | `/scenario/{id}?format=yaml` | — | `ScenarioModel` (YAML) | `routes/scenario.py` |
| `PUT` | `/scenario/{id}` | `ScenarioModel` (JSON or YAML) | `{"status": "ok"}` | `routes/scenario.py` |
| `DELETE` | `/scenario/{id}` | — | `{"status": "ok"}` | `routes/scenario.py` |
| `POST` | `/optimize` | `{"scenario_id": str, "pareto": bool}` | `OptimizeResult` | `routes/optimize.py` |
| `POST` | `/pareto` | `{"scenario_id": str, "n_points": int}` | `list[ParetoPoint]` | `routes/pareto.py` |
| `POST` | `/mpc/run` | `{"scenario_id": str, "n_steps": int, "mode": "lp"\|"nn"}` | `MPCLog` | `routes/mpc.py` |
| `POST` | `/llm/chat` | `{"messages": [...], "model": str}` | `LLMResponse` | `routes/llm.py` |

### 5.3 请求/响应模型

```python
# orchestration/api/schemas.py — Pydantic request/response models（与 frontend/types/scenario.ts 手动同步）

class ErrorResponse(BaseModel):
    status: str = "error"
    detail: str
    error_code: str

class OptimizeRequest(BaseModel):
    scenario_id: str
    pareto: bool = False

class CostBreakdown(BaseModel):
    capex_cny: float; fuel_cny: float; electricity_cny: float; carbon_cny: float; total_cny: float

class OptimizeResult(BaseModel):
    scenario_id: str
    status: str                                  # "optimal" | "infeasible" | "timeout" | "error"
    objective: float | None
    solver_time_s: float
    capacities: dict[str, dict[str, float]]       # {source_id: {zone_id: capacity_mw}}
    storage_capacities: dict[str, dict[str, float]]  # {storage_id: {zone_id: capacity_mwh}}
    dispatch: dict[str, dict[str, list[float]]]   # {source_id: {zone_id: [t0, t1, ...]}}
    storage_soc: dict[str, dict[str, list[float]]]# {storage_id: {zone_id: [t0, t1, ...]}}
    cost_breakdown: CostBreakdown | None
    total_emission_tco2: float | None
    lcoh_cny_per_mwh: float | None
    renewable_share: float | None
    dual_values: dict[str, float] | None           # optimal 时对偶价格
    slack_report: dict[str, float] | None          # infeasible 时约束松弛量

class ParetoPoint(BaseModel):
    cost_cny: float; emission_tco2: float
    capacities: dict[str, dict[str, float]]
    renewable_share: float; lcoh_cny_per_mwh: float

class MPCTimestep(BaseModel):
    t: int
    forecast: dict[str, dict[str, list[float]]]
    executed: dict[str, dict[str, float]]
    indoor_temp: dict[str, float]
    soc: dict[str, dict[str, float]]

class MPCLog(BaseModel):
    scenario_id: str
    mode: Literal["lp", "nn"]
    timesteps: list[MPCTimestep]
    metrics: MPCMetrics  # {total_cost_cny, total_emission_tco2, comfort_violation_count, regret_pct}
```

### 5.4 错误处理

所有路由统一错误响应格式：

```json
{"status": "error", "detail": "Scenario not found: xxx", "error_code": "NOT_FOUND"}
```

| HTTP 状态 | 场景 |
|-----------|------|
| 404 | 无效 scenario_id |
| 422 | Pydantic 校验失败 |
| 500 | HiGHS 求解失败 / ONNX 模型未加载 |
| 504 | 求解超时（`solver_timeout_s` 到期）——返回当前 best feasible |

### 5.5 生命周期

- **启动**：加载 ONNX 模型（若存在）→ 加载场景注册表 `data/config/scenarios.yaml`
- **运行**：每个请求独立加载 `data/derived/{scenario_id}/scenario.json` → `ScenarioModel` → 构造 `Config` → 调用 `orchestration/core/`（+ `thermasim/` in-process）→ 返回 JSON（重端点 LP 段经线程池）
- **关闭**：释放 ONNX session 内存

---

