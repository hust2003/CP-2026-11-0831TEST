"""C10——统一空间选址约束。

读取逐 zone 的 ``siting`` 对象并施加容量上界：
不可用技术设零容量。若存在 ``x_new`` 则对其操作（投资 LP），
若存在 ``x_capacity`` 则对其操作（运行 LP）。
"""

from collections.abc import Callable

import pyomo.environ as pyo

from contracts import Config, ModelInput, SitingConstraints
from thermanexus.optimization.constraints._registry import register


@register("siting")
def add_siting_constraints(
    model: pyo.ConcreteModel,
    config: Config,
    model_input: ModelInput,
) -> None:
    """统一空间选址约束（C10）——逐 zone 技术可用性容量上界。

    对不可用技术设零容量（热泵在无水源区域、太阳能光热在辐照不足区
    域等）。仅操作 ``x_new``（投资 LP 决策变量）——运行 LP 的
    ``x_capacity`` 是固定 Param，其上界已由调用方编码。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``x_new`` Var 方有意义）。
    config : Config
        场景配置（消费 ``config.spatial.zones`` 的 ``siting`` 字段）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    zone_map = {z.id: z for z in config.spatial.zones}

    # 受选址限制的技术 → 容量上限读取函数（从 SitingConstraints 取值）。
    # 未列出的技术不受选址约束（上界保持默认 +inf）。
    # 天然气技术（gas_chp / gas_boiler）受管道基础设施约束——偏远乡村
    # gas_available=false 时容量上界归零（2026-08-20，虚拟城郊村场景需求）。
    siting_caps: dict[str, Callable[[SitingConstraints], float]] = {
        "solar_thermal": lambda s: s.solar_max_mw,
        "water_source_hp": lambda s: (
            1e9 if s.water_source_available else 0.0
        ),
        "industrial_waste_heat": lambda s: s.waste_heat_max_mw,
        "gas_chp": lambda s: 1e9 if s.gas_available else 0.0,
        "gas_boiler": lambda s: 1e9 if s.gas_available else 0.0,
    }

    # Only x_new (Var in investment LP) supports setub().
    # x_capacity is a fixed Param in operation/MPC context;
    # its bounds are already encoded in the values set by the caller.
    if not hasattr(model, "x_new"):
        return

    cap_var = model.x_new
    for i in model.I:
        for z in model.Z:
            zone = zone_map.get(z)
            if zone is None:
                # zone 不在 config.spatial.zones 中 → 不可用，容量上界 0。
                cap_var[i, z].setub(0.0)
                continue
            fn = siting_caps.get(i)
            if fn is not None:
                limit = fn(zone.siting)
                current = pyo.value(cap_var[i, z].ub)
                # 仅收紧上界（不放宽）——避免覆盖其他约束已设的更紧上界。
                if limit < current:
                    cap_var[i, z].setub(limit)
