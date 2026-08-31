"""orchestration profiling 消费方——run/sweep/report CLI 子命令。

依赖方向合法：orchestration → thermanexus（thermanexus 不反向感知）。
"""

from orchestration.core.profiling.runner import run_profile

__all__ = ["run_profile"]
