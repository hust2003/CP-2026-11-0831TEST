"""物理组件模型。

已实现：
    building.py          — 1R1C 建筑热动态模型（传热+通风+太阳+内热源）
    piecewise.py         — 分段线性化（1D/2D SOS2、CHP 可行域、管段拆分、储热分层）
    heat_source.py       — 9 种热源 ABC + 子类（燃煤CHP、燃气CHP、燃气锅炉、
    热泵、太阳能、余热、生物质、电锅炉）
    storage.py           — 5 种储热 ABC + 子类（TTES/PTES/BTES/ATES/TCES）
    network.py           — 一次管网（PipeSegment + DistrictHeatingNetwork + 水力校核）
    distribution.py      — 二次管网（SecondaryNetwork — 枝/环拓扑判别）
    capture_unit.py      — 碳捕集单元（MEA 吸收——再生热/耗电/热回收）
    pipe_aging.py       — 管道老化模型（CJJ/T 185 幂律衰减——龄期→剩余能力系数）
    source_degradation.py— 热源衰减模型（半寿命参数化——燃气轮机 5yr→50%）
    pipe_dynamics.py    — 管道动态特性（热惯性 τ_RC + 传输时滞 τ 纯物性计算）

所有模型仅依赖 contracts，不依赖优化层。
"""

from thermanexus.physics.building import (
    ARCHETYPES,
    CP_AIR,
    RHO_AIR,
    RHO_CP,
    Building1R1C,
    BuildingParams,
)
from thermanexus.physics.capture_unit import (
    CarbonCaptureUnit,
)
from thermanexus.physics.distribution import (
    SecondaryNetwork,
)
from thermanexus.physics.heat_source import (
    AirSourceHP,
    BiomassBoiler,
    CoalCHP,
    ElectricBoiler,
    GasBoiler,
    GasCHP,
    GroundSourceHP,
    HeatSource,
    IndustrialWasteHeat,
    SolarThermal,
    WaterSourceHP,
)
from thermanexus.physics.network import (
    DistrictHeatingNetwork,
    HydraulicCheckReport,
    HydraulicFeasibilityReport,
    HydraulicInput,
    PipeSegment,
    PipeViolation,
    ThermalInertiaCoeffs,
    check_hydraulic_feasibility,
)
from thermanexus.physics.piecewise import (
    ConvexHull,
    PiecewiseLinear1D,
    PiecewiseLinear2D,
    SegmentedPipe,
    TwoNodeStorage,
)
from thermanexus.physics.pipe_dynamics import (
    PipeDynamicStats,
    city_scale_dynamic_impact,
    compute_thermal_inertia_time_constant,
    compute_transport_delay,
)
from thermanexus.physics.pipe_aging import (
    PipeAgingParams,
    PipeAgingReport,
    aging_factor,
    assess_pipe,
    degraded_capacity,
    remaining_life_years,
)
from thermanexus.physics.source_degradation import (
    SourceDegradationParams,
    SourceDegradationReport,
    assess_source,
    capacity_factor,
    end_of_life_age,
)
from thermanexus.physics.source_degradation import (
    degraded_capacity as degraded_source_capacity,
)
from thermanexus.physics.source_degradation import (
    remaining_life_years as remaining_source_life_years,
)
from thermanexus.physics.storage import (
    AquiferStorage,
    BoreholeStorage,
    PitStorage,
    SOCRecurrenceCoeffs,
    TankStorage,
    ThermalStorage,
    ThermochemicalStorage,
)

__all__ = [
    # building
    "BuildingParams", "Building1R1C", "ARCHETYPES",
    "RHO_AIR", "CP_AIR", "RHO_CP",
    # piecewise
    "PiecewiseLinear1D", "PiecewiseLinear2D", "ConvexHull",
    "SegmentedPipe", "TwoNodeStorage",
    # pipe dynamics (C5/C6)
    "PipeDynamicStats", "city_scale_dynamic_impact",
    "compute_thermal_inertia_time_constant", "compute_transport_delay",
    # heat_source
    "HeatSource", "CoalCHP", "GasCHP", "GasBoiler", "AirSourceHP",
    "WaterSourceHP", "GroundSourceHP", "SolarThermal",
    "IndustrialWasteHeat", "BiomassBoiler", "ElectricBoiler",
    # storage
    "ThermalStorage", "SOCRecurrenceCoeffs", "TankStorage",
    "PitStorage", "BoreholeStorage", "AquiferStorage",
    "ThermochemicalStorage",
    # network
    "PipeSegment", "DistrictHeatingNetwork",
    "HydraulicFeasibilityReport", "ThermalInertiaCoeffs",
    # hydraulic checker (moved from forge/)
    "HydraulicInput", "PipeViolation", "HydraulicCheckReport",
    "check_hydraulic_feasibility",
    # distribution
    "SecondaryNetwork",
    # capture
    "CarbonCaptureUnit",
    # pipe aging (C1)
    "PipeAgingParams", "PipeAgingReport", "assess_pipe",
    "degraded_capacity", "remaining_life_years", "aging_factor",
    # source degradation (C2)
    "SourceDegradationParams", "SourceDegradationReport", "assess_source",
    "capacity_factor", "degraded_source_capacity", "end_of_life_age",
    "remaining_source_life_years",
]
