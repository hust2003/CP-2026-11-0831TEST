"""数据管线。

已实现（Sprint 2）：
    weather.py         — 气象数据（WeatherData + 辐照度模型 + 度时数）
    demand.py          — 热需求生成（1R1C 稳态逐区逐时）
    clustering.py      — 典型日选取（k-medoids）
    io.py              — 外部文件读取 + SCADA 清洗与校验
    demand_source.py   — DemandSource ABC + 3 实现
    calibration.py     — 1R1C 参数 LS 标定
    persistence.py     — 数据持久化到 data/derived/（weather/demand/clusters）
    pipeline.py        — 数据管线编排 → ModelInput

所有模块仅依赖 contracts/ + physics/ + 科学计算库（NumPy/pandas/scikit-learn/scipy）。
"""

from thermanexus.data.calibration import (
    calibrate_building_params,
)
from thermanexus.data.clustering import (
    compute_cluster_weights,
    select_typical_days,
)
from thermanexus.data.demand import (
    generate_demand_profiles,
)
from thermanexus.data.demand_source import (
    DemandSource,
    HistoricalDemandSource,
    HybridDemandSource,
    PhysicsDemandSource,
)
from thermanexus.data.io import (
    clean_scada_data,
    load_scada_csv,
    load_scada_parquet,
    validate_scada_schema,
)
from thermanexus.data.persistence import (
    clear_all_cache,
    clear_scenario_cache,
    list_cached_scenarios,
    load_clusters_cache,
    load_demand_cache,
    load_weather_cache,
    pipeline_hash,
    save_clusters,
    save_demand,
    save_model_input,
    save_weather,
)
from thermanexus.data.pipeline import (
    PipelineResult,
    assemble_model_input,
    run_scenario_pipeline,
)
from thermanexus.data.weather import (
    WeatherData,
    degree_hours,
    load_weather,
    plane_irradiance_auto,
    plane_irradiance_isotropic,
    plane_irradiance_perez,
)

__all__ = [
    # weather
    "WeatherData", "degree_hours", "load_weather",
    "plane_irradiance_auto", "plane_irradiance_isotropic", "plane_irradiance_perez",
    # demand
    "generate_demand_profiles",
    # clustering
    "select_typical_days", "compute_cluster_weights",
    # io
    "load_scada_csv", "load_scada_parquet",
    "clean_scada_data", "validate_scada_schema",
    # demand_source
    "DemandSource", "PhysicsDemandSource", "HistoricalDemandSource",
    "HybridDemandSource",
    # calibration
    "calibrate_building_params",
    # persistence
    "pipeline_hash", "clear_scenario_cache", "clear_all_cache",
    "list_cached_scenarios",
    "load_weather_cache", "save_weather",
    "load_demand_cache", "save_demand",
    "load_clusters_cache", "save_clusters",
    "save_model_input",
    # pipeline
    "PipelineResult",
    "assemble_model_input",
    "run_scenario_pipeline",
]
