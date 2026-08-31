"""优化层数据默认值加载器。

从 ``data/config/default_optimization.yaml`` 读取约束工厂/求解器的硬编码
fallback 默认值。集中管理，避免散落在各约束模块中的魔法数字。

使用::

    from thermanexus.optimization._default_params import get_default_params
    params = get_default_params()
    delta_t = params.pipe_flow.design_delta_t_K

首次调用加载并缓存；后续调用返回缓存副本（YAML 修改需重启生效，
与 ``data/config/scenario_defaults.yaml`` 同语义）。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_DEFAULTS_PATH = Path("data/config/default_optimization.yaml")

_cache: dict[str, Any] | None = None


def get_default_params() -> dict[str, Any]:
    """加载并缓存优化层默认值 YAML。

    Returns
    -------
    dict
        解析后的 YAML 字典（顶层 keys: pipe_flow, diagnostics, network）。
    """
    global _cache
    if _cache is not None:
        return _cache
    import yaml

    path = _DEFAULTS_PATH
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        logger.warning(
            "default_optimization.yaml not found at %s — using built-in fallbacks",
            path,
        )
        raw = _BUILT_IN_FALLBACK
    except Exception as exc:
        logger.warning(
            "Failed to load default_optimization.yaml (%s) — using built-in fallbacks",
            exc,
        )
        raw = _BUILT_IN_FALLBACK
    _cache = raw if raw is not None else _BUILT_IN_FALLBACK
    return _cache


def invalidate_cache() -> None:
    """清除缓存——测试或动态重载后调用。"""
    global _cache
    _cache = None


# YAML 加载失败时的内置兜底（与 YAML 同值，保证极端情况下仍可运行）。
_BUILT_IN_FALLBACK: dict[str, Any] = {
    "pipe_flow": {
        "design_delta_t_K": 30.0,
        "return_temp_C": 45.0,
    },
    "diagnostics": {
        "default_lp_hours": 2880,
        "default_source_capacity_mw": 100.0,
    },
    "network": {
        "sinuosity_factor": 1.3,
    },
}
