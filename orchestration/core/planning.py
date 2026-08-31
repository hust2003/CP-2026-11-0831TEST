"""orchestration.core.planning —— 向后兼容 re-export。

实现已迁移至 ``orchestration.core.flows``（按域拆分子包）。
本模块保留为 shim，保证现有 40+ 消费者零改动。

私有符号（``_infer_conflict_hints``、``_extract_investment_outputs``、
``_mpc_windows``、``_detect_renewable_source_ids``、``_legacy_baseline_id``、
``_ensure_derived_with_solve``）仍可 ``from orchestration.core.planning import``
到——由 flows 子包 re-export 后经本模块再次 re-export。
"""

from orchestration.core.flows import *  # noqa: F401,F403
from orchestration.core.flows import (  # noqa: F401,F403
    _ensure_derived_with_solve,
    _extract_investment_outputs,
    _infer_conflict_hints,
    _mpc_windows,
)

# scenario_path 通过 flows._shared 的 __all__ 显式 re-export——测试 patch
# ``planning.scenario_path`` 契约（test_financial_analysis.test_legacy_baseline_id_*）。

# scenario_path 保留在 planning 命名空间——测试 patch ``planning.scenario_path``
# 契约（test_financial_analysis.test_legacy_baseline_id_*）；flows.analysis 经
# ``_planning.scenario_path`` 调用保证 patch 生效。
from thermanexus.data.paths import scenario_path  # noqa: F401
