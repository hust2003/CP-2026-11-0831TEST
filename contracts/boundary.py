"""气象、热需求与电价数据格式。

这些模式将原先数据生产者（thermasim、CSV 文件、SCADA）与数据消费者
（thermanexus 优化模块、MPC 控制器）之间的隐式契约显式化。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from contracts.scenario import ScenarioModel


class WeatherProfile(BaseModel):
    """Hourly weather data for a single coordinate or zone.

    All arrays are length T (number of timesteps).
    """

    timesteps: list[int] = Field(description="Hour indices [0, 1, ..., T-1]")
    # 显式 alias：to_camel 会把 T_ambient → tAmbient、GHI → ghi（首字母缩写
    # 被小写化），与前端类型 TAmbient/GHI 不一致——必须显式覆盖。
    T_ambient: list[float] = Field(
        alias="TAmbient", description="Outdoor dry-bulb temperature [°C]"
    )
    GHI: list[float] = Field(alias="GHI", description="Global horizontal irradiance [W/m²]")
    wind_speed: list[float] = Field(default_factory=list, description="Wind speed [m/s], optional")

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class DemandProfile(BaseModel):
    """Hourly heat demand for one or more zones.

    ``demand[t][z]`` = heat demand at timestep t for zone z [MW].
    If single-zone, ``demand[t][0]``.
    """

    zone_ids: list[str] = Field(description="Zone identifiers in order")
    timesteps: list[int] = Field(description="Hour indices [0, 1, ..., T-1]")
    demand: list[list[float]] = Field(description="demand[t][z] in MW, shape [T, Z]")
    source: Literal["physics", "historical", "hybrid", "synthetic", "experimental"] = "synthetic"

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ElectricityPriceCurve(BaseModel):
    """Time-of-use electricity price curve.

    If ``prices`` is a single float, it is broadcast to all timesteps.
    """

    timesteps: list[int] = Field(description="Hour indices [0, 1, ..., T-1]")
    prices: list[float] = Field(
        description="Electricity price [CNY/MWh] per timestep, or single value"
    )
    currency: str = "CNY"
    unit: str = "MWh"

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class GeneratedScenario(BaseModel):
    """Aggregate output of the data generation pipeline.

    Groups scenario configuration, weather, demand, and electricity price
    into a single API response envelope.
    """

    scenario: ScenarioModel = Field(description="ScenarioModel instance")
    weather: WeatherProfile = Field(description="Synthetic weather profile")
    demand: DemandProfile = Field(description="Zone-level heat demand profile")
    electricity: ElectricityPriceCurve = Field(description="TOU electricity price curve")

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
