"""约束注册表——基于装饰器的注册 + 调度循环。"""

import functools
from collections.abc import Callable

from pyomo.environ import ConcreteModel

from contracts import Config, ModelInput
from thermanexus.profiling import profiling

# Each factory: (model, config, model_input) -> None
ConstraintFactory = Callable[[ConcreteModel, Config, ModelInput], None]

CONSTRAINT_REGISTRY: dict[str, ConstraintFactory] = {}


def register(name: str) -> Callable[[ConstraintFactory], ConstraintFactory]:
    """Decorator that registers a constraint factory under *name*.

    注册的工厂被包装为计时埋点（``build.constraint.{name}``）——disabled
    时 pass-through 零开销；``functools.wraps`` 保签名与元数据。

    Usage::

        @register("capacity")
        def add_capacity_constraints(model, config, input):
            ...
    """

    def _decorator(fn: ConstraintFactory) -> ConstraintFactory:
        if name in CONSTRAINT_REGISTRY:
            raise ValueError(
                f"Constraint factory {name!r} already registered"
            )

        @functools.wraps(fn)
        def _wrapped(
            model: ConcreteModel, config: Config, model_input: ModelInput
        ) -> None:
            with profiling.timed(f"build.constraint.{name}"):
                fn(model, config, model_input)

        CONSTRAINT_REGISTRY[name] = _wrapped
        return _wrapped

    return _decorator


def dispatch(
    model: ConcreteModel,
    config: Config,
    model_input: ModelInput,
    constraint_names: list[str],
) -> None:
    """Invoke constraint factories by name.

    Parameters
    ----------
    model : ConcreteModel
        Pyomo model to add constraints to.
    config : Config
        Scenario configuration (Pydantic model).
    model_input : ModelInput
        Timeseries data bundle.
    constraint_names : list[str]
        Ordered list of registered factory names to invoke.

    Raises
    ------
    KeyError
        If a name in *constraint_names* was never registered.
    """
    # Record active constraint names on the model.  Constraint factories
    # (e.g. thermal_balance) gate their variable references on whether the
    # defining constraint of that variable is active — otherwise an
    # unconstrained free variable (storage discharge without
    # storage_dynamics) can satisfy balances at zero cost.
    # (S1 T2: pipe-flow terms no longer need a gate — q⁺/q⁻ conserve heat
    # structurally; C4 "network" factory was removed.)
    model._active_constraints = set(constraint_names)

    with profiling.timed("build.constraints"):
        for name in constraint_names:
            CONSTRAINT_REGISTRY[name](model, config, model_input)


# -- activation sets ----------------------------------------------------------

# S1 D57（T2）：C4 "network" 已移除——管损并入 C2 节点平衡的每管常量
# pipe_loss（_thermal_balance.py），不再需要独立网络约束工厂。
# S1 T3：新增 "pipe_flow"（_pipe_flow.py）——w_p ≥ q⁺+q⁻ 峰值绑定 + 容量
# 硬约束；模式判定以 _active_constraints 含 "peak_demand"（投资 LP 专有）
# 为标记（dispatch 时 x_new 尚不存在，见 _pipe_flow.py docstring）。
# S1 T4：新增 "pipe_cost"（_pipe_cost.py）——P_new 管径 CAPEX + 泵耗年成本
# SOS2 双列表（投资 LP 专用；含 SOS2 的模型由纯 LP 变为 MIP——见该模块
# docstring 的求解器路径记录）。
# 2026-08-11（I-1 治本，spec 2026-08-11）：新增 "peak_flow_floor"
# （_peak_flow_floor.py）——w_p 全季峰值流量下限，注入 peak_flow_param[p]
# 时激活；未注入 → no-op（向后兼容）。
# 2026-08-11（I-1 根因治本，spec 2026-08-11 温度分级兜底）：新增
# "peak_temp_capacity"（_peak_temp_capacity.py）——极端冷日可行源容量
# 下限，注入 t_req_peak 时激活；未注入 → no-op（向后兼容）。
# 2026-08-12（T7 蓄冷门控）："cooling_gate" 前移至 "storage_dynamics" 之前
# ——C3 cold_storage 时段门控复用 cooling_gate 挂载的 cooling_mask_param，
# 顺序不对则门控在真实 dispatch 中静默失效（factory 内 hasattr 探测）。
# 2026-08-19（管道热惯性 + 传输时滞融入 LP）：新增 "pipe_dynamics"
# （_pipe_dynamics.py）——管壁温度递推（C5）+ 传输时滞耦合（C6）；
# pipe_tau_rc_h / pipe_delay_steps 注入时激活，无注入 → no-op（向后兼容）。
INVESTMENT_CONSTRAINTS: list[str] = [
    "capacity",
    "peak_demand",
    "pipe_flow",
    "pipe_dynamics",
    "pipe_cost",
    # low_temp_network 必须先于 thermal_balance——C2' 产消者注入项的 hasattr
    # 门控要求 x_prosumer_inject 在 C2 规则求值前存在（algorithm/22 §4.4）。
    "low_temp_network",
    "thermal_balance",
    # cooling_gate 必须先于 storage_dynamics——C3 cold_storage 时段门控复用
    # 其挂载的 cooling_mask_param（T7 2026-08-12；顺序守卫见
    # tests/test_constraints/test_storage.py）。
    "cooling_gate",
    "storage_dynamics",
    "ramp",
    "supply_temp",
    "tree",
    "siting",
    "electric_balance",
    "high_grade",
    "cascade",
    "seasonal_storage",
    "chp_coupling",
    "substation",
    "legacy_temp",
    "legacy_network",
    "peak_flow_floor",
    "peak_temp_capacity",
    "low_temp_network",
]

OPERATION_CONSTRAINTS: list[str] = [
    "capacity",
    "pipe_flow",
    "pipe_dynamics",
    # low_temp_network 必须先于 thermal_balance（C2' 注入项门控，algorithm/22 §4.4）。
    "low_temp_network",
    "thermal_balance",
    # cooling_gate 必须先于 storage_dynamics（同上——C3 消费其
    # cooling_mask_param 做蓄冷时段门控）。
    "cooling_gate",
    "storage_dynamics",
    "ramp",
    "supply_temp",
    "comfort",
    "tree",
    "siting",
    "electric_balance",
    "grid_interaction",
    # ^ C11b（E1 以电定热调峰）：高峰窗口购电功率上限。peak_demand_limit_MW
    #   = None 时工厂 no-op（向后兼容）。仅运行 LP（x_grid_import 存在）。
    "high_grade",
    "cascade",
    "carbon_capture",
    "min_uptime",
    "chp_min_load",
    "biomass_supply",
    "chp_coupling",
    "city_mode",
    "legacy_temp",
    "legacy_network",
    "substation",
    "low_temp_network",
]
