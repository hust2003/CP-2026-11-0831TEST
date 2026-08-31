"""管网输送能力约束（C17）——新热源出力受限于既有管网剩余容量。

对于非既有（new）热源，其出力之和受限于 zone 级既有管网剩余输送能力::

    sum(x_out[t, i, z] for i in new_sources) <= existing_pipe_capacity[z]

既有热源（``source_type == "existing"``）出力不受此限——它们已占用管网
输送能力，剩余容量全部留给新热源。

数据来源 ``ModelInput.existing_pipe_capacity``（逐 zone 剩余输送能力 [MW]），
由 _base_model.py 注入为 ``model._legacy_capacity`` Param。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("legacy_network")
def add_legacy_network_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """管网输送能力约束（C17）——新热源出力受限于既有管网剩余容量。

    对每个 zone ``z``，非既有热源出力之和不得超过该 zone 级既有管网
    剩余输送能力。既有热源（``source_type == "existing"``）出力不受此限。

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``_legacy_capacity`` Param 方激活）。
    config : Config
        场景配置（消费 ``techno_economic.source_params`` 区分既有/新热源）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    if not hasattr(model, "_legacy_capacity"):
        return

    # 从技术经济目录识别既有热源（source_type == "existing"）。
    existing_sources: set[str] = set()
    _te = getattr(config, "techno_economic", None)
    if _te is not None:
        for sid in model.I:
            sp = _te.source_params.get(sid)
            if sp is not None and sp.source_type == "existing":
                existing_sources.add(sid)

    # 新热源 = 全集 − 既有热源（剩余容量全部留给新热源）。
    new_sources = [i for i in model.I if i not in existing_sources]
    if not new_sources:
        return

    def _capacity_rule(
        m: pyo.ConcreteModel, t: object, z: object
    ) -> object:
        # 新热源出力总和 ≤ 该 zone 既有管网剩余输送能力。
        return sum(m.x_out[t, i, z] for i in new_sources) <= m._legacy_capacity[z]

    model.legacy_capacity_limit = pyo.Constraint(
        model.T, model.Z, rule=_capacity_rule
    )
