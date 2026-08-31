"""气象预报 provider 实现——Oracle（典型年切片）+ Biased（模拟 NWP 偏差）。

零 HTTP：真实 NWP httpx 客户端 P2 延后（api/ 层，spec §4.3）。
"""

from __future__ import annotations

from typing import Any

import numpy as np

from contracts import WeatherForecast


class OracleForecastProvider:
    """从全季已知天气按绝对季节小时索引切片未来 horizon 小时（完美预见）。

    构造参数 ``weather`` 为全季天气对象（消费 ``T_out`` 属性；闭环传
    ``ClosedLoopInputs.weather``——与 ModelInput 同源）。
    """

    def __init__(self, weather: Any) -> None:
        self._t_out = list(weather.T_out)

    async def fetch(
        self, *, city: str, scenario_id: str, t: int, horizon: int
    ) -> WeatherForecast:
        if t + horizon > len(self._t_out):
            raise ValueError(
                f"weather forecast out of range: t={t} + horizon={horizon} > "
                f"len(T_out)={len(self._t_out)}"
            )
        # 显式 alias 构造：mypy（pydantic 内置集成）只认 TAmbient=（assemble.py 同款先例）
        return WeatherForecast(
            horizon_start=t,
            TAmbient=self._t_out[t : t + horizon],
            source="oracle",
        )


class BiasedForecastProvider:
    """模拟 NWP：Oracle 基础上叠加高斯偏差（演示/测试用，零 HTTP）。

    ``bias_std_C`` 为偏差幅度（默认 1.0），``seed`` 固定时输出可复现。
    """

    def __init__(
        self,
        oracle: OracleForecastProvider,
        *,
        bias_std_C: float = 1.0,  # noqa: N803 — 领域单位记号（_C 后缀，契约同款先例）
        seed: int | None = None,
    ) -> None:
        self._oracle = oracle
        self._bias_std_C = bias_std_C
        self._rng = np.random.default_rng(seed)

    async def fetch(
        self, *, city: str, scenario_id: str, t: int, horizon: int
    ) -> WeatherForecast:
        oracle_fc = await self._oracle.fetch(
            city=city, scenario_id=scenario_id, t=t, horizon=horizon
        )
        biased = [
            float(v + self._rng.normal(0.0, self._bias_std_C))
            for v in oracle_fc.T_ambient
        ]
        return WeatherForecast(
            horizon_start=t,
            TAmbient=biased,
            source="nwp",
        )
