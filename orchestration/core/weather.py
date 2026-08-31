"""气象预报源协议——闭环注入点（零 HTTP，仿 closed_loop.SimulatorBackend）。

orchestration/core 零 HTTP 硬约束：协议只是签名；httpx 实现放 api/ 层
（P2 延后，见 spec §4.3）。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from contracts import WeatherForecast


@runtime_checkable
class WeatherForecastProvider(Protocol):
    """未来气象预报源——闭环注入点，零 HTTP。

    ``t`` 为季节小时索引（绝对时钟，预报起点，对齐 ModelInput 时间线）；
    ``horizon`` 为预报小时数（闭环传窗口长度）。
    """

    async def fetch(
        self, *, city: str, scenario_id: str, t: int, horizon: int
    ) -> WeatherForecast: ...
