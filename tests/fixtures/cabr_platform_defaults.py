"""CABR 建研能碳云 (aihvac.online) 平台默认参数提取。

2026-06-15 Playwright 实测抓取。三个已运行模块的示例参数，
可作为 thermanexus BuildingParams / EconomicParams 的测试 fixture。

完整 API 响应数据 (大型 JSON) 存入同目录:
    mteng_params.json          — GET  /api/mteng_params       (405 KB)
    trnsys_beijing_office.json — POST /api/trnsys/calculate   (574 KB)
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# 模块 1: 建筑全年冷热负荷计算
# URL: https://aihvac.online/pages/calbui_ai/index.html
# 场景: 北京办公建筑, 7455 m²
# ---------------------------------------------------------------------------

BUILDING_LOAD_BEIJING_OFFICE = {
    "meta": {
        "module": "建筑负荷云计算与AI分析",
        "building_type": "办公建筑",
        "city": "Beijing",
        "lat": 39.9,
        "lng": 116.4,
    },
    "geometry": {
        "volume_m3": 29329,
        "floor_area_m2": 7455.0,
    },
    "wall_areas_m2": {
        "east": 652.0,
        "south": 1955.0,
        "west": 652.0,
        "north": 1955.0,
        "roof": 675.0,
    },
    "window_areas_m2": {
        "east": 261.0,
        "south": 782.0,
        "west": 261.0,
        "north": 782.0,
        "roof": 0.0,
    },
    "wall_K_W_per_m2K": {
        "east": 0.5,
        "south": 0.5,
        "west": 0.5,
        "north": 0.5,
        "roof": 0.45,
    },
    "window_K_W_per_m2K": {
        "east": 2.4,
        "south": 2.4,
        "west": 2.4,
        "north": 2.4,
        "roof": 2.4,
    },
    "ventilation": {
        "ach_total": 0.6,
    },
    "internal_heat": {
        "has_internal_gains": True,
        "schedule_type": "办公建筑",
        "summer_T_indoor_C": 26,
        "summer_RH": 60,
        "winter_T_indoor_C": 18,
    },
    # --- 结算结果 (用于端到端验证) ---
    "expected_results": {
        "max_heating_kW": 422.27,
        "max_cooling_kW": 526.95,
        "max_sensible_cooling_kW": 410.48,
        "annual_heating_kWh": 501700,
        "annual_cooling_kWh": 357600,
        "heating_intensity_kWh_per_m2": 67.3,
        "cooling_intensity_kWh_per_m2": 48.0,
    },
}

# 衍生: 集总 1R1C 参数 (用于 our BuildingParams)
BUILDING_LOAD_BEIJING_OFFICE_LUMPED = {
    "floor_area_m2": 7455.0,
    "volume_m3": 29329,
    "envelope_area_m2": 5889.0,       # Σ walls + roof = 652+1955+652+1955+675
    "window_to_wall_ratio": 2086.0 / 5889.0,  # Σ windows / envelope ≈0.354
    # 面积加权平均 U 值 (wall + window 混为一体, 1R1C 集总模型使用)
    "U_wall_W_per_m2K": (
        652 * 0.5 + 1955 * 0.5 + 652 * 0.5 + 1955 * 0.5 + 675 * 0.45
        + 261 * 2.4 + 782 * 2.4 + 261 * 2.4 + 782 * 2.4
    ) / (5889.0 + 2086.0),  # ≈1.00 (含窗加权)
    "shgc": 0.6,  # 平台未暴露, 使用 CABR 常见默认值
    "ach_total": 0.6,
    "internal_gains_W_per_m2": 5.0,  # 办公建筑标准值
}

# ---------------------------------------------------------------------------
# 模块 2: 热泵+多能源系统 配置优化与能碳分析
# URL: https://aihvac.online/pages/multi_eng/multi_energy_opt.html
# ---------------------------------------------------------------------------

MULTI_ENERGY_SYSTEM_DEFAULTS = {
    "capacities_kW": {
        "gshp": 700,          # 地源热泵
        "ashp": 150,          # 空气源热泵
        "electric_chiller": 200,  # 电制冷机
        "gas_boiler": 1800,   # 燃气锅炉
        "storage_tank_m3": 200,  # 蓄能水箱
    },
    "cop": {
        "gshp_heating": 4.00,
        "gshp_cooling": 4.50,
        "ashp_heating": 2.60,
        "ashp_cooling": 3.70,
        "electric_chiller": 5.00,
    },
    "efficiency": {
        "boiler_efficiency_pct": 86,
        "gas_calorific_value_kWh_per_m3": 10.00,
    },
    "unit_cost_CNY_per_kW_or_m3": {
        "gshp_system": 2000,
        "ashp_system": 1500,
        "electric_chiller_system": 500,
        "gas_boiler_system": 800,
        "storage_tank": 1000,
    },
    "carbon_factors": {
        "electricity_kg_per_kWh": 0.5306,
        "gas_kg_per_m3": 2.16,
    },
    "economics": {
        "discount_rate_pct": 5,
        "lifetime_years": 20,
        "residual_value_rate": 0.10,
    },
}

# ---------------------------------------------------------------------------
# 模块 5: 热电智能协同策略生成
# URL: https://aihvac.online/pages/OptGCLRX/index.html
# 场景: 光-储-冷-热-蓄 24h 运行优化
# ---------------------------------------------------------------------------

THERMOELECTRIC_COOPT_DEFAULTS = {
    "meta": {
        "module": "热电智能协同策略生成",
        "horizon_h": 24,
        "description": "光伏+电池+冷机/热泵+蓄冷蓄热+动态电价 24h 运行优化",
    },
    "time": {
        "current_hour": 0,
    },
    "grid": {
        "feed_in_price_CNY_per_kWh": 0.35,
    },
    "heat_pump_or_chiller": {
        "cop_direct": 5.2,   # 直接供冷/供热 COP
        "cop_storage": 4.8,  # 蓄冷/蓄热时 COP
    },
    "thermal_storage": {
        "current_charge_kWh": 0,
        "capacity_kWh": 8000,
        "charge_rate": 0.2,   # fraction of capacity per hour
        "discharge_rate": 0.2,
    },
    "battery": {
        "current_charge_kWh": 0,
        "capacity_kWh": 300,
        "efficiency": 0.98,
        "charge_power_kW": 100,
        "discharge_power_kW": 90,
    },
    "profiles_24h": {
        "description": "以下为平台允许用户上传/修改的 24h 时间序列",
        "cooling_or_heating_load_kW": "用户提供 (逐时)",
        "electric_load_kW": "用户提供 (除制冷制热外的其他负荷)",
        "pv_generation_kW": "用户提供 (逐时光伏出力)",
        "electricity_price_CNY_per_kWh": "用户提供 (逐时电价)",
    },
}

# ---------------------------------------------------------------------------
# 模块 7: 地埋管地源热泵专业计算 (GSlab)
# URL: https://aihvac.online/pages/gslab/index.html
# 标准: GB50366 简化算法
# ---------------------------------------------------------------------------

GSLAB_DEFAULTS = {
    "soil": {
        "thermal_conductivity_W_per_mK": 1.4,     # 岩土体平均导热系数 λs
        "thermal_diffusivity_1e6_m2_per_s": 1.1,  # 岩土体热扩散率 α
        "initial_temperature_C": 15,               # 岩土体初始温度 tg
    },
    "design_temperature_C": {
        "summer_tmax": 35,    # 夏季供回水平均温度上限
        "winter_tmin": 5.5,   # 冬季供回水平均温度下限
    },
    "heat_pump": {
        "rated_cooling_kW": 1500,   # 额定冷负荷 Qc
        "EER": 5.2,                 # 制冷性能系数
        "rated_heating_kW": 1500,   # 额定热负荷 Qh
        "COP": 4.0,                 # 供热性能系数
    },
    "u_tube": {
        "inner_diameter_m": 0.026,       # U型管内径 di
        "outer_diameter_m": 0.032,       # U型管外径 do
        "thermal_conductivity_W_per_mK": 0.42,  # U型管导热系数 λp
        "convection_coeff_W_per_m2K": 2370,     # 内壁对流换热系数 K
    },
    "borehole": {
        "type": "单U埋管",            # 单U 或 双U
        "depth_m": 70,                # 埋管深度
        "diameter_m": 0.2,            # 钻孔直径 db
        "grout_conductivity_W_per_mK": 2.1,  # 灌浆材料导热系数 λb
        "spacing_m": 5.0,             # 钻孔间距
        "arrangement": "5×5",         # 钻孔排列 (行列数)
    },
    "operation": {
        "pulse_load_duration_h": 4,   # 短期脉冲负荷连续运行时间 τp
        "season_duration_day": 120,   # 采暖季或空调季运行时间 τ
        "cooling_run_fraction": 0.35, # 制冷运行份额 Fc
        "heating_run_fraction": 0.4,  # 制热运行份额 Fh
    },
}

# ---------------------------------------------------------------------------
# API 端点 (抓包确证)
# 平台所有计算均通过 JSON API 服务端执行
# ---------------------------------------------------------------------------

CABR_API_ENDPOINTS = {
    "building_load": {
        "url": "https://aihvac.online/api/trnsys/calculate",
        "method": "POST",
        "engine": "TRNSYS (Fortran)",
        "response_time_ms": 7107,
        "response_size_kb": 574,
    },
    "multi_energy_params": {
        "url": "https://aihvac.online/api/mteng_params",
        "method": "GET",
        "description": "多能源系统默认参数 + 8760h 负荷 + 24h 电价曲线",
    },
    "thermoelectric_optimize": {
        "url": "https://aihvac.online/api/optimize_json",
        "method": "POST",
        "description": "热电协同 24h 优化求解 (实测失败——需完整时序数据)",
    },
}

# 从 /api/mteng_params 抓取的默认参数 (完整)
MULTI_ENERGY_API_DEFAULTS = {
    "default_config": {
        "COP_gshp_h": 4.0,
        "COP_gshp_c": 4.5,
        "COP_ashp_h": 2.6,
        "COP_ashp_c": 3.7,
        "COP_ec": 5.0,
        "eta_blr": 0.9,
        "Q_gas": 10,              # 燃气热值 kWh/m³
        "inv_gshp": 2000,         # 元/kW
        "inv_ashp": 1600,
        "inv_ec": 1400,
        "inv_blr": 500,
        "inv_tank": 1000,
        "inv_control": 200,
        "n": 20,                  # 寿命年数
        "RC_ratio": 0.1,          # 残值率
        "X": 0.05,                # 折现率
        "electricity_carbon_factor": 0.5306,  # kg/kWh
        "gas_carbon_factor": 2.16,            # kg/m³
        "skip_day_num": 1,
        # 北京一般工商业峰谷电价 (24h)
        "ele_price_con": [
            0.36, 0.36, 0.36, 0.36, 0.36, 0.36, 0.36, 0.36,  # 0-7h 低谷
            0.94, 0.94, 0.94,                                   # 8-10h 高峰
            0.68, 0.68, 0.68, 0.68, 0.68, 0.68, 0.68,         # 11-17h 平段
            1.06, 1.06, 1.06,                                   # 18-20h 尖峰
            0.94, 0.94, 0.36,                                   # 21-23h 高峰→低谷
        ],
        # 北京天然气价格 (24h, 居民用气恒定)
        "gas_price_con": [3.76] * 24,
    },
}

# ---------------------------------------------------------------------------
# 天气 API (Open-Meteo)
# 平台使用的免费气象数据源
# ---------------------------------------------------------------------------

OPEN_METEO_CONFIG = {
    "forecast_url": "https://api.open-meteo.com/v1/forecast",
    "archive_url": "https://archive-api.open-meteo.com/v1/archive",
    "parameters": [
        "temperature_2m",
        "relative_humidity_2m",
        "wind_speed_10m",
        "shortwave_radiation",
    ],
    "forecast_days": 2,
    "archive_lookback_days": 30,
    "license": "CC-BY 4.0 (free, no API key required)",
}

# ---------------------------------------------------------------------------
# 城市坐标 (平台暴露的 7 个城市 + Open-Meteo 坐标)
# ---------------------------------------------------------------------------

CABR_CITIES = {
    "Beijing":   (39.9, 116.4),
    "Chengdu":   (30.57, 104.07),
    "Guangzhou": (23.13, 113.26),
    "Hangzhou":  (30.29, 120.15),
    "Harbin":    (45.75, 126.63),
    "Jinan":     (36.67, 116.98),
    "Shanghai":  (31.23, 121.47),
}
