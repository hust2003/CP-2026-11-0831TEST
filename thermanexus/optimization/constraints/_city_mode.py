"""城市场景约束（C15）——根据 city_type 限制可用热源组合。

胡景童演讲三类场景：

- ``northern_large``——北方大城市：保留 must_run CHP，分布式热源容量占比 ≤ 30%。
- ``northern_small``——北方小县城：无 must_run CHP，热泵容量占比 ≥ 50%。
- ``southern_new``——南方新兴城市：全类型可用，无额外约束。

约束仅在有 ``x_new``（投资 LP）时激活；运行 LP 下 ``x_new`` 不存在，
工厂静默跳过，不影响既有场景。
"""

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register

# 默认分布式热源命名关键词——容量分散、单站容量小。
# 可通过 config.distributed_keywords 覆盖。
_DEFAULT_DISTRIBUTED_KEYWORDS = (
    "air_source", "ashp", "water_source", "wshp", "electric", "eboiler",
)

# 默认热泵命名关键词——驱动能源为电力，取热于环境（空气/水/地源）。
# 可通过 config.heat_pump_keywords 覆盖。
_DEFAULT_HEAT_PUMP_KEYWORDS = (
    "air_source", "ashp", "water_source", "wshp", "ground_source", "gshp",
)


@register("city_mode")
def add_city_mode_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    if not hasattr(model, "city_type"):
        return
    # 仅投资 LP 有容量决策变量；运行 LP 下跳过。
    if not hasattr(model, "x_new"):
        return

    city_type = pyo.value(model.city_type)

    # 从 config 读取比例参数，缺失时 fallback 到历史硬编码值。
    # 防御性：config 类型注解为 Config，但遗留调用路径可能传 None
    params = getattr(config, "city_mode_params", None) if config is not None else None  # type: ignore[redundant-expr]
    dist_cap_frac = (
        params.distributed_cap_fraction if params else 0.3
    )
    hp_min_frac = (
        params.heat_pump_min_fraction if params else 0.5
    )

    # 从 config 读取关键词列表，缺失时 fallback 到默认值。
    _dist_keywords = getattr(config, "distributed_keywords", None) or _DEFAULT_DISTRIBUTED_KEYWORDS
    _hp_keywords = getattr(config, "heat_pump_keywords", None) or _DEFAULT_HEAT_PUMP_KEYWORDS

    distributed_sources = [
        i for i in model.I if any(k in i.lower() for k in _dist_keywords)
    ]
    heat_pump_sources = [
        i for i in model.I if any(k in i.lower() for k in _hp_keywords)
    ]

    if city_type == "northern_large" and distributed_sources:
        # 分布式热源容量占比 ≤ dist_cap_frac 总新投容量。
        model.dist_cap_limit = pyo.Constraint(
            rule=lambda m: (
                sum(m.x_new[i, z] for i in distributed_sources for z in m.Z)
                <= dist_cap_frac * sum(m.x_new[i, z] for i in m.I for z in m.Z)
            )
        )

    elif city_type == "northern_small" and heat_pump_sources:
        # 热泵容量占比 ≥ hp_min_frac 总新投容量。
        model.hp_min_frac = pyo.Constraint(
            rule=lambda m: (
                sum(m.x_new[i, z] for i in heat_pump_sources for z in m.Z)
                >= hp_min_frac * sum(m.x_new[i, z] for i in m.I for z in m.Z)
            )
        )

    # southern_new: 无额外约束。
