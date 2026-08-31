"""CHP 热电耦合约束（O9）。

背压式 CHP 机组的电-热出力满足凸多边形可行域：

    A[k,0] * x_chp_elec[t,i,z] + A[k,1] * x_out[t,i,z] <= b[k]

其中凸包顶点由 ``CoalCHP.feasible_region()`` 给出（B2 Eq. 4-6）。
创建 ``x_chp_elec[t,i,z]`` 电力变量，并将凸包约束按时间步写入模型。

仅当模型上存在 ``_chp_units`` 集合时激活。此时 C11 电力平衡
（ ``_electric_balance.py`` ）也因 ``hasattr(model, "x_chp_elec")``
为 True 而自动激活——CHP 发电项被计入电力平衡。

参考文献
--------
B2 Eq. (4-6) —— 背压式 CHP 可行域（电-热耦合多边形）。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("chp_coupling")
def add_chp_coupling_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """CHP 电-热可行域耦合约束（O9）。

    对每个 must_run CHP 机组 ``i``，创建电力出力变量
    ``x_chp_elec[t,i,z]`` 并施加凸包耦合约束。凸包由物理模块
    ``CoalCHP.feasible_region()`` 给出，按时间步逐条写入。
    """
    if not hasattr(model, "_chp_units"):
        return

    # Create electric output variable for CHP units (MW).
    model.x_chp_elec = pyo.Var(
        model.T, model._chp_units, model.Z, domain=pyo.NonNegativeReals
    )

    # Build the convex-hull coupling constraints per CHP unit per timestep.
    from thermanexus.physics.heat_source import CoalCHP

    for i in model._chp_units:
        # Reconstruct the feasible region from the unit's nameplate params.
        # max_load_mw / min_load_pct / power_to_heat_ratio are read from
        # the technology catalogue; fall back to SourceParams defaults when
        # the catalogue is absent.
        _te = getattr(config, "techno_economic", None)
        _sp = _te.source_params.get(i) if _te is not None else None
        _max_load = _sp.max_load_mw if _sp is not None else 300.0
        _min_load_pct = _sp.min_load_pct if _sp is not None else 0.40
        _p2h = _sp.power_to_heat_ratio if _sp is not None else None

        chp = CoalCHP(
            name=i,
            max_load_mw=_max_load,
            min_load_pct=_min_load_pct,
            power_to_heat_ratio=_p2h,
        )
        hull = chp.feasible_region()
        # 防御性：类型标注返回非 None，运行时仍可能为 None
        if hull is None:
            continue  # type: ignore[unreachable]

        # Coupling constraints: A @ [P_e, P_h] <= b, per timestep & zone.
        for t in model.T:
            for z in model.Z:
                for k, (row, rhs) in enumerate(zip(hull.A, hull.b, strict=True)):
                    constr = (
                        row[0] * model.x_chp_elec[t, i, z]
                        + row[1] * model.x_out[t, i, z]
                        <= rhs
                    )
                    setattr(model, f"_chp_coupling_{i}_{t}_{z}_{k}", constr)
