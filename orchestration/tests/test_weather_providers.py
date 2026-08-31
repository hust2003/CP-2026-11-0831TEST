"""orchestration.backends.weather — 气象预报 provider 测试（零 HTTP）。

async 断言遵循本包先例（test_closed_loop.py）：同步测试函数 + asyncio.run
（项目未装 pytest-asyncio/pytest-anyio 插件，未注册 pytest.mark.asyncio）。
"""

import asyncio

import numpy as np
import pytest

from contracts import WeatherForecast
from orchestration.backends.weather import BiasedForecastProvider, OracleForecastProvider
from orchestration.core.weather import WeatherForecastProvider


class _Weather:
    """WeatherData 最小 stand-in（provider 只消费 T_out）。"""

    def __init__(self, t_out: list[float]) -> None:
        self.T_out = list(t_out)


class TestOracleForecastProvider:
    def test_slices_future_horizon(self):
        """fetch(t, horizon) 返回 T_out[t:t+horizon]，source=oracle。"""
        weather = _Weather([float(i) for i in range(100)])
        provider = OracleForecastProvider(weather)
        fc = asyncio.run(
            provider.fetch(city="xian", scenario_id="xian-001", t=10, horizon=48)
        )
        assert isinstance(fc, WeatherForecast)
        assert fc.horizon_start == 10
        assert fc.T_ambient == list(range(10, 58))
        assert fc.source == "oracle"

    def test_matches_model_input_slice(self):
        """与闭环旧路径同源同值：model_inputs[t].T_ambient[:horizon]。"""
        weather = _Weather([float(i) for i in range(100)])
        provider = OracleForecastProvider(weather)
        fc = asyncio.run(
            provider.fetch(city="xian", scenario_id="xian-001", t=37, horizon=48)
        )
        assert fc.T_ambient == [float(i) for i in range(37, 85)]

    def test_raises_on_overflow(self):
        """t + horizon > len(T_out) → ValueError（装配封顶，越界 = bug）。"""
        provider = OracleForecastProvider(_Weather([float(i) for i in range(50)]))
        with pytest.raises(ValueError, match="out of range"):
            asyncio.run(
                provider.fetch(city="xian", scenario_id="xian-001", t=10, horizon=48)
            )


class TestBiasedForecastProvider:
    def test_adds_gaussian_bias_and_marks_nwp(self):
        """偏差均值≈0、std≈bias_std_C、source=nwp。"""
        weather = _Weather([20.0] * 2000)
        provider = BiasedForecastProvider(
            OracleForecastProvider(weather), bias_std_C=2.0, seed=7
        )
        fc = asyncio.run(
            provider.fetch(city="xian", scenario_id="xian-001", t=0, horizon=500)
        )
        assert fc.source == "nwp"
        assert abs(np.mean(fc.T_ambient) - 20.0) < 0.3
        assert abs(np.std(fc.T_ambient) - 2.0) < 0.3

    def test_deterministic_with_seed(self):
        """同 seed → 同偏差序列（测试/演示可复现）。"""
        weather = _Weather([20.0] * 100)
        p1 = BiasedForecastProvider(OracleForecastProvider(weather), bias_std_C=1.0, seed=42)
        p2 = BiasedForecastProvider(OracleForecastProvider(weather), bias_std_C=1.0, seed=42)
        fc1 = asyncio.run(p1.fetch(city="c", scenario_id="s", t=0, horizon=48))
        fc2 = asyncio.run(p2.fetch(city="c", scenario_id="s", t=0, horizon=48))
        assert fc1.T_ambient == fc2.T_ambient

    def test_conforms_to_protocol(self):
        """双实现符合 WeatherForecastProvider 协议（runtime_checkable）。"""
        oracle = OracleForecastProvider(_Weather([0.0] * 48))
        biased = BiasedForecastProvider(oracle)
        assert isinstance(oracle, WeatherForecastProvider)
        assert isinstance(biased, WeatherForecastProvider)
