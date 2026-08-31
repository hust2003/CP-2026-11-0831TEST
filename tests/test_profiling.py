"""ProfilingRegistry 语义测试——零依赖 hook 原语。"""

from __future__ import annotations

import time
from typing import Any

import pytest

from thermanexus.profiling import ProfilingRegistry


@pytest.fixture
def reg() -> ProfilingRegistry:
    return ProfilingRegistry()


def test_disabled_records_nothing(reg: ProfilingRegistry) -> None:
    with reg.timed("a"):
        time.sleep(0.001)
    assert reg.snapshot() == {}


def test_enable_records_elapsed(reg: ProfilingRegistry) -> None:
    reg.enable()
    with reg.timed("a"):
        time.sleep(0.01)
    snap = reg.snapshot()
    assert set(snap) == {"a"}
    assert snap["a"]["count"] == 1
    assert snap["a"]["elapsed_s"] >= 0.01
    assert snap["a"]["children"] == {}


def test_nesting_creates_parent_child(reg: ProfilingRegistry) -> None:
    reg.enable()
    with reg.timed("parent"):
        with reg.timed("child"):
            time.sleep(0.001)
    snap = reg.snapshot()
    assert "parent" in snap
    assert snap["parent"]["children"]["child"]["count"] == 1


def test_same_name_aggregates(reg: ProfilingRegistry) -> None:
    reg.enable()
    for _ in range(3):
        with reg.timed("a"):
            time.sleep(0.001)
    snap = reg.snapshot()
    assert snap["a"]["count"] == 3
    assert snap["a"]["elapsed_s"] >= 0.003


def test_exception_still_records(reg: ProfilingRegistry) -> None:
    reg.enable()
    with pytest.raises(RuntimeError):
        with reg.timed("a"):
            raise RuntimeError("boom")
    assert "a" in reg.snapshot()


def test_snapshot_returns_nested_dict(reg: ProfilingRegistry) -> None:
    reg.enable()
    with reg.timed("a"):
        with reg.timed("b"):
            time.sleep(0.001)
        with reg.timed("c"):
            time.sleep(0.001)
    snap = reg.snapshot()
    assert set(snap["a"]["children"]) == {"b", "c"}


def test_snapshot_is_point_in_time_copy(reg: ProfilingRegistry) -> None:
    reg.enable()
    with reg.timed("a"):
        time.sleep(0.001)
    snap = reg.snapshot()
    reg.reset()
    # 快照必须独立于内部树——reset 后仍可读
    assert "a" in snap


def test_reset_clears(reg: ProfilingRegistry) -> None:
    reg.enable()
    with reg.timed("a"):
        pass
    reg.reset()
    assert reg.snapshot() == {}


def test_profile_decorator(reg: ProfilingRegistry) -> None:
    reg.enable()

    @reg.profile("fn")
    def fn(x: int) -> int:
        time.sleep(0.001)
        return x * 2

    assert fn(3) == 6
    assert reg.snapshot()["fn"]["count"] == 1


def test_profile_decorator_disabled(reg: ProfilingRegistry) -> None:
    @reg.profile("fn")
    def fn(x: int) -> int:
        return x

    assert fn(1) == 1
    assert reg.snapshot() == {}


def test_register_wraps_with_timing() -> None:
    # register 的包装埋点走模块单例 profiling（非 fixture 的独立实例）
    from thermanexus.optimization.constraints._registry import (
        CONSTRAINT_REGISTRY,
        register,
    )
    from thermanexus.profiling import profiling

    profiling.enable()
    calls: list[str] = []

    @register("test_profile_factory")
    def factory(model: Any, config: Any, model_input: Any) -> None:
        calls.append("called")

    try:
        with profiling.timed("build.constraints"):
            CONSTRAINT_REGISTRY["test_profile_factory"](None, None, None)
        assert calls == ["called"]
        snap = profiling.snapshot()
        assert "build.constraint.test_profile_factory" in snap["build.constraints"]["children"]
    finally:
        profiling.disable()
        CONSTRAINT_REGISTRY.pop("test_profile_factory")


def test_register_wraps_preserves_signature() -> None:
    from thermanexus.optimization.constraints._registry import (
        CONSTRAINT_REGISTRY,
        register,
    )

    @register("test_profile_sig")
    def factory(model: Any, config: Any, model_input: Any) -> None:
        return None

    try:
        wrapped = CONSTRAINT_REGISTRY["test_profile_sig"]
        assert wrapped.__name__ == "factory"
        assert wrapped.__wrapped__ is not None
    finally:
        CONSTRAINT_REGISTRY.pop("test_profile_sig")


def test_dispatch_records_build_constraints() -> None:
    # dispatch 需要真实 model（_active_constraints 属性赋值）+ 模块单例；
    # 用临时注册的哑工厂隔离，避免依赖真实 capacity 工厂的完整模型环境
    import pyomo.environ as pyo

    from thermanexus.optimization.constraints._registry import (
        CONSTRAINT_REGISTRY,
        dispatch,
        register,
    )
    from thermanexus.profiling import profiling

    profiling.enable()
    model = pyo.ConcreteModel()

    @register("test_profile_dispatch")
    def dummy_factory(model: Any, config: Any, model_input: Any) -> None:
        return None

    try:
        with profiling.timed("build.model"):
            dispatch(model, None, None, ["test_profile_dispatch"])  # type: ignore[arg-type]
        snap = profiling.snapshot()
        assert "build.constraints" in snap["build.model"]["children"]
    finally:
        profiling.disable()
        CONSTRAINT_REGISTRY.pop("test_profile_dispatch")
