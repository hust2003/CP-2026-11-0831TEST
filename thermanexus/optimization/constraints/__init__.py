"""投资 LP、运行 LP 和 MPC 的约束工厂。

每个工厂是本目录中一个独立模块。导入任意模块会通过 ``@register``
装饰器自动将工厂注册到 ``CONSTRAINT_REGISTRY`` 中。

公共 API
----------
- ``CONSTRAINT_REGISTRY``——约束名称 → 工厂可调用对象的映射字典
- ``dispatch()``——按名称列表调用已注册工厂
- ``INVESTMENT_CONSTRAINTS``——投资 LP 中激活的约束名称
- ``OPERATION_CONSTRAINTS``——运行 LP / MPC 中激活的约束名称
"""

# 工厂模块——导入即注册（按需增量添加）
import thermanexus.optimization.constraints._biomass  # noqa: F401  5B4
import thermanexus.optimization.constraints._capacity  # noqa: F401  C1
import thermanexus.optimization.constraints._capture  # noqa: F401  C9
import thermanexus.optimization.constraints._carbon_capture  # noqa: F401
import thermanexus.optimization.constraints._cascade  # noqa: F401  C14
import thermanexus.optimization.constraints._chp  # noqa: F401  O8
import thermanexus.optimization.constraints._chp_coupling  # noqa: F401  O9
import thermanexus.optimization.constraints._city_mode  # noqa: F401  C15
import thermanexus.optimization.constraints._comfort  # noqa: F401  C7
import thermanexus.optimization.constraints._cooling_gate  # noqa: F401  溴化锂制冷段时段门控（0.1.41）
import thermanexus.optimization.constraints._electric_balance  # noqa: F401  C11
import thermanexus.optimization.constraints._grid_interaction  # noqa: F401  C11b 以电定热调峰 E1
import thermanexus.optimization.constraints._high_grade  # noqa: F401  C12
import thermanexus.optimization.constraints._legacy_network  # noqa: F401  C17
import thermanexus.optimization.constraints._legacy_temp  # noqa: F401  C16
import thermanexus.optimization.constraints._low_temp_network  # noqa: F401  C19 低温二次网（产消者注入 + 旁通）
import thermanexus.optimization.constraints._min_uptime  # noqa: F401  legacy（默认关闭）
import thermanexus.optimization.constraints._peak_demand  # noqa: F401  C1 扩展
import thermanexus.optimization.constraints._peak_flow_floor  # noqa: F401  I-1 w_p 全季峰值下限（2026-08-11）
import thermanexus.optimization.constraints._peak_temp_capacity  # noqa: F401  I-1 温度分级容量兜底（2026-08-11）
import thermanexus.optimization.constraints._piecewise  # noqa: F401  5 个工具工厂
import thermanexus.optimization.constraints._pipe_cost  # noqa: F401  管径 CAPEX+泵耗 SOS2（S1 T4）
import thermanexus.optimization.constraints._pipe_dynamics  # noqa: F401  管道热惯性递推 + 传输时滞耦合（C5/C6，spec 2026-08-19）
import thermanexus.optimization.constraints._pipe_flow  # noqa: F401  峰值/管容（S1 T3）
import thermanexus.optimization.constraints._ramp  # noqa: F401  C5
import thermanexus.optimization.constraints._seasonal_storage  # noqa: F401  C13
import thermanexus.optimization.constraints._siting  # noqa: F401  C10
import thermanexus.optimization.constraints._storage  # noqa: F401  C3
import thermanexus.optimization.constraints._substation  # noqa: F401  C18
import thermanexus.optimization.constraints._supply_temp  # noqa: F401  C6
import thermanexus.optimization.constraints._thermal_balance  # noqa: F401  C2
import thermanexus.optimization.constraints._tree  # noqa: F401  C8
from thermanexus.optimization.constraints._registry import (
    CONSTRAINT_REGISTRY,
    INVESTMENT_CONSTRAINTS,
    OPERATION_CONSTRAINTS,
    ConstraintFactory,
    dispatch,
    register,
)

__all__ = [
    "CONSTRAINT_REGISTRY",
    "INVESTMENT_CONSTRAINTS",
    "OPERATION_CONSTRAINTS",
    "ConstraintFactory",
    "dispatch",
    "register",
]
