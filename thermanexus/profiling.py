"""零依赖性能测量 hook 原语。

仅使用标准库——不 import 任何包内模块（依赖规则：thermanexus 内部各层
均可安全引用）。默认 disabled：``timed()`` 返回 ``nullcontext()``，
生产路径单次判断开销。消费方在 orchestration/core/profiling/。
"""

from __future__ import annotations

import copy
import functools
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from typing import Any, TypeVar

F = TypeVar("F", bound=Callable[..., Any])

_Node = dict[str, Any]  # {"count": int, "elapsed_s": float, "children": dict}


class ProfilingRegistry:
    """嵌套计时注册表。

    语义：
    - ``timed(name)`` 上下文管理器——嵌套调用自动成为父子（栈结构）；
      异常时 finally 收尾仍记录；不吞异常。
    - 同一 name 在相同父节点下多次出现 → 聚合 count + 累计 elapsed_s。
    - 进程内测量为单线程——并行 = 多进程（sbatch 数组），不做 thread-local。
    """

    def __init__(self) -> None:
        self._enabled = False
        self._stack: list[_Node] = []
        self._tree: dict[str, _Node] = {}

    def enable(self) -> None:
        self._enabled = True

    def disable(self) -> None:
        self._enabled = False

    def reset(self) -> None:
        self._stack.clear()
        self._tree.clear()

    def timed(self, name: str) -> AbstractContextManager[None]:
        if not self._enabled:
            return nullcontext()
        t0 = time.perf_counter()
        node = self._current_children().setdefault(
            name, {"count": 0, "elapsed_s": 0.0, "children": {}}
        )
        node["count"] += 1
        self._stack.append(node)

        @contextmanager
        def _ctx() -> Iterator[None]:
            try:
                yield
            finally:
                node["elapsed_s"] += time.perf_counter() - t0
                self._stack.pop()

        return _ctx()

    def profile(self, name: str) -> Callable[[F], F]:
        """函数级装饰器埋点（内部用 timed）。"""

        def _deco(fn: F) -> F:
            @functools.wraps(fn)
            def _wrapper(*args: Any, **kwargs: Any) -> Any:
                with self.timed(name):
                    return fn(*args, **kwargs)

            return _wrapper  # type: ignore[return-value]

        return _deco

    def snapshot(self) -> dict[str, _Node]:
        """返回嵌套树的**深拷贝**：{name: {"count", "elapsed_s", "children"}}。

        快照是时间点拷贝——与内部 ``_tree`` 完全独立；后续 ``reset()``
        （如 MPC repeat 每轮先 snapshot 再 reset）不会破坏已取出的快照。
        """
        return copy.deepcopy(self._tree)

    def _current_children(self) -> dict[str, _Node]:
        return self._stack[-1]["children"] if self._stack else self._tree


profiling = ProfilingRegistry()
