"""MPC 控制指令与状态观测模式。

thermanexus MPC 控制器向 thermasim 发送 ``ControlCommand``。
thermasim 向 thermanexus 返回 ``Observation``（状态 + 传感器噪声）。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class ControlCommand(BaseModel):
    """MPC control action for a single timestep.

    Sent from thermanexus MPC → thermasim /simulate/step.
    """

    timestep: int = Field(description="Current timestep index")
    source_setpoints: dict[str, float] = Field(
        default_factory=dict,
        description="source_id → output setpoint [MW]",
    )
    storage_commands: dict[str, float] = Field(
        default_factory=dict,
        description="storage_id → charge (+) / discharge (-) rate [MW]",
    )
    pump_speeds: dict[str, float] = Field(
        default_factory=dict,
        description="pump_id → speed fraction [0, 1]",
    )

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class NoiseFlags(BaseModel):
    """Optional sensor fault / noise flags for debugging and demo.

    When a flag is True, the corresponding sensor value in the Observation
    has artificial noise or fault applied.
    """

    temperature_sensor_fault: bool = False
    flow_sensor_fault: bool = False
    soc_sensor_fault: bool = False

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Observation(BaseModel):
    """System state observation for a single timestep.

    Returned from thermasim → thermanexus MPC after /simulate/step.
    Represents what the MPC controller "sees" — may include sensor noise.
    """

    timestep: int = Field(description="Current timestep index")
    node_temperatures: dict[str, float] = Field(
        default_factory=dict,
        description="node_id → measured temperature [°C]",
    )
    pipe_flows: dict[str, float] = Field(
        default_factory=dict,
        description="pipe_id → measured mass flow [kg/s]",
    )
    storage_soc: dict[str, float] = Field(
        default_factory=dict,
        description=(
            "storage_id → measured state of charge [0, 1]（LayeredStorage "
            "分数语义）；蓄冷键 \"cold_storage_{zone}\" = zone 蓄冷 SOC "
            "绝对值 [MWh 冷]（与 [0,1] 分数语义区分，spec §4.4）"
        ),
    )
    zone_indoor_temps: dict[str, float] = Field(
        default_factory=dict,
        description=(
            "zone_id → ensemble-mean indoor temperature [°C]（validation "
            "闭环——LP 舒适度基线 vs 2R1C 物理仿真）。Phase 2：引擎按 "
            "station_id 分组后，此字段键为 station_id（缺省回退 zone_id）。"
        ),
    )
    station_indoor_temps: dict[str, float] = Field(
        default_factory=dict,
        description=(
            "station_id → ensemble-mean indoor temperature [°C]（三级递阶 "
            "Phase 2——原子单元 = 1 换热站 + 1 二次网）。"
        ),
    )
    zone_indoor_temps_agg: dict[str, float] = Field(
        default_factory=dict,
        description=(
            "zone_id → area-weighted mean indoor temperature [°C]（三级递阶 "
            "Phase 2——规划单元聚合：站群按建筑面积加权平均至 zone）。"
        ),
    )
    super_zone_indoor_temps: dict[str, float] = Field(
        default_factory=dict,
        description=(
            "super_zone_id → area-weighted mean indoor temperature [°C]（三级 "
            "递阶 Phase 2——LP 单元聚合：zone 按建筑面积加权平均至 super-zone）。"
        ),
    )
    noise_flags: NoiseFlags = Field(default_factory=NoiseFlags)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
