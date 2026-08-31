"""C4 移除 + 反馈环软约束删除测试——S1 T2/T6。

- C4 ``network`` 工厂已从注册表摘除（管损语义并入 C2 节点平衡的
  ``pipe_loss`` 单扣，见 test_optimization/test_pipe_flow.py）
- S1 T6：``_network.py::add_velocity_soft_constraint`` 随反馈环整体删除——
  模块不存在，注册表保持无 "network"。
"""

import importlib

import pytest

from thermanexus.optimization.constraints import (
    CONSTRAINT_REGISTRY,
    INVESTMENT_CONSTRAINTS,
    OPERATION_CONSTRAINTS,
)


def test_c4_factory_removed_from_registry():
    """C4 network 工厂不再注册（registry 摘除）。"""
    assert "network" not in CONSTRAINT_REGISTRY
    assert "network" not in INVESTMENT_CONSTRAINTS
    assert "network" not in OPERATION_CONSTRAINTS


def test_velocity_soft_constraint_module_deleted():
    """反馈环软约束工厂模块已整体删除（T6）。"""
    with pytest.raises(ImportError):
        importlib.import_module("thermanexus.optimization.constraints._network")
