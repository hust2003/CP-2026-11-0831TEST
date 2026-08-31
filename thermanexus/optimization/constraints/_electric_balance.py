"""C11——电力平衡约束。

Sum_i x_chp_elec[t,i,z] + x_grid_import[t] - x_grid_export[t]
    - Sum_i capture_elec[t,i,z]
    - Sum_{i in grid-electric} Sum_z x_out[t,i,z] / efficiency[i]
    = 0

Activates when the model has CHP generation, carbon capture consumption,
or grid-electric sources (electric boiler, heat pumps).  The latter draw
grid power to produce heat and must be accounted for in the balance.

**泵耗段（S1 T4 移除，spec §3.3 P2-16）**：管网泵电耗不再折算进 C11——
泵耗改在 **cost 目标显式泵耗成本项**（``objectives.py`` 消费
``_pipe_cost.py::pipe_pump_coefs_mw_per_mw`` 的逐管闭式系数：
``pump[t] = Σ_p (q⁺+q⁻)·ΔP_p/(ρ·cp·ΔT·η_pump)``，P0-2）。这同时解决
存量管与无电网源场景下泵耗缺失的问题。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


def _is_grid_electric(name: str) -> bool:
    """A source that consumes grid electricity (vs. solar / waste-heat).

    Mirrors the dispatch logic in
    ``thermanexus.physics.heat_source.HeatSource.from_params``.
    Kept as a local copy to avoid circular import with ``_base_model``.
    """
    n = name.lower()
    return (
        "electric" in n
        or "eboiler" in n
        or "air_source" in n
        or "ashp" in n
        or "water_source" in n
        or "wshp" in n
    )


@register("electric_balance")
def add_electric_balance(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """电力平衡约束（C11）——电网交换 + CHP 发电 + 碳捕集电耗 + 电网电热源。

    对每个时间步 ``t``，电力收支平衡：CHP 发电 + 电网输入 − 电网输出
    − 碳捕集电耗 − 电网电热源电耗 = 0。
    泵耗段已移除（S1 T4 / P2-16：泵电耗进 cost 目标显式项）。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``x_chp_elec`` / ``x_capture_elec`` /
        ``x_grid_import`` 至少其一方激活）。
    config : Config
        场景配置（本约束不直接消费）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    has_chp = hasattr(model, "x_chp_elec")
    has_capture = hasattr(model, "x_capture_elec")
    has_grid = hasattr(model, "x_grid_import")
    if not (has_chp or has_capture or has_grid):
        return

    def _balance_rule(m: pyo.ConcreteModel, t: object) -> object:
        lhs = 0.0
        # CHP 发电项（正：发电注入电网）。
        if hasattr(m, "x_chp_elec"):
            lhs += sum(
                m.x_chp_elec[t, i, z] for i in m.I for z in m.Z
            )
        # 电网输入（正：从电网受电）。
        if hasattr(m, "x_grid_import"):
            lhs += m.x_grid_import[t]
        # 电网输出（负：向电网返售）。
        if hasattr(m, "x_grid_export"):
            lhs -= m.x_grid_export[t]
        # 碳捕集电耗（负：捕集装置耗电）。
        if hasattr(m, "x_capture_elec"):
            lhs -= sum(
                m.x_capture_elec[t, i, z] for i in m.I for z in m.Z
            )
        # Grid-electric sources (electric boiler, heat pumps) consume grid
        # power: electrical input = thermal output / efficiency.
        if hasattr(m, "x_grid_import"):
            for i in m.I:
                if _is_grid_electric(i):
                    eta = (
                        pyo.value(m.efficiency[i])
                        if hasattr(m, "efficiency")
                        else 1.0
                    )
                    if eta > 0:
                        # 电网电热源电耗 = 热出力 / 效率（负：从电网取电）。
                        lhs -= sum(
                            m.x_out[t, i, z] / eta for z in m.Z
                        )
        # 泵耗段 S1 T4 移除（P2-16）：泵电耗进 cost 目标，不在 C11 折算。
        return lhs == 0.0

    model.electric_balance = pyo.Constraint(
        model.T, rule=_balance_rule
    )
