"""Canonical building archetype catalogues.

Shared by thermanexus and thermasim — zero internal dependencies.
Values grouped by northern / southern climate zones; keys match scenario
JSON ``building_type`` enum values and LLM function-calling tools.
"""

from contracts.scenario import BuildingArchetype

# ---------------------------------------------------------------------------
# Single-building archetype catalogue
# ---------------------------------------------------------------------------

ARCHETYPES: dict[str, BuildingArchetype] = {
    "residential_heavy": BuildingArchetype(
        floor_area_m2=100.0,
        envelope_area_m2=250.0,
        volume_m3=300.0,
        U_wall_W_per_m2K=1.0,
        shgc=0.6,
        window_to_wall_ratio=0.2,
        ach_total=0.3,
        internal_gains_W_per_m2=3.0,
        thermal_mass_kJ_per_m2K=300.0,
        T_indoor_setpoint=20.0,
    ),
    "residential_light": BuildingArchetype(
        floor_area_m2=100.0,
        envelope_area_m2=250.0,
        volume_m3=300.0,
        U_wall_W_per_m2K=0.8,
        shgc=0.5,
        window_to_wall_ratio=0.3,
        ach_total=0.5,
        internal_gains_W_per_m2=4.0,
        thermal_mass_kJ_per_m2K=80.0,
        T_indoor_setpoint=20.0,
    ),
    "commercial": BuildingArchetype(
        floor_area_m2=500.0,
        envelope_area_m2=900.0,
        volume_m3=1800.0,
        U_wall_W_per_m2K=0.6,
        shgc=0.4,
        window_to_wall_ratio=0.4,
        ach_total=1.0,
        internal_gains_W_per_m2=15.0,
        thermal_mass_kJ_per_m2K=150.0,
        T_indoor_setpoint=20.0,
    ),
    "industrial": BuildingArchetype(
        floor_area_m2=2000.0,
        envelope_area_m2=4000.0,
        volume_m3=12000.0,
        U_wall_W_per_m2K=0.5,
        shgc=0.3,
        window_to_wall_ratio=0.1,
        ach_total=2.0,
        internal_gains_W_per_m2=30.0,
        thermal_mass_kJ_per_m2K=100.0,
        T_indoor_setpoint=16.0,
    ),
    "southern_residential": BuildingArchetype(
        floor_area_m2=100.0,
        envelope_area_m2=250.0,
        volume_m3=300.0,
        U_wall_W_per_m2K=0.6,
        shgc=0.45,
        window_to_wall_ratio=0.35,
        ach_total=0.4,
        internal_gains_W_per_m2=5.0,
        thermal_mass_kJ_per_m2K=120.0,
        T_indoor_setpoint=20.0,
    ),
    "southern_commercial": BuildingArchetype(
        floor_area_m2=500.0,
        envelope_area_m2=900.0,
        volume_m3=1800.0,
        U_wall_W_per_m2K=0.5,
        shgc=0.35,
        window_to_wall_ratio=0.45,
        ach_total=0.8,
        internal_gains_W_per_m2=20.0,
        thermal_mass_kJ_per_m2K=100.0,
        T_indoor_setpoint=20.0,
    ),
}

# ---------------------------------------------------------------------------
# Zone-aggregated building archetype catalogue
# ---------------------------------------------------------------------------

ARCHETYPES_ZONE_AGGREGATED: dict[str, BuildingArchetype] = {
    "residential_heavy": BuildingArchetype(
        floor_area_m2=40_000.0,
        volume_m3=120_000.0,
        envelope_area_m2=80_000.0,
        U_wall_W_per_m2K=0.6,
        shgc=0.5,
        window_to_wall_ratio=0.20,
        ach_total=0.5,
        internal_gains_W_per_m2=5.0,
        thermal_mass_kJ_per_m2K=400.0,
        T_indoor_setpoint=20.0,
    ),
    "residential_light": BuildingArchetype(
        floor_area_m2=40_000.0,
        volume_m3=120_000.0,
        envelope_area_m2=80_000.0,
        U_wall_W_per_m2K=1.2,
        shgc=0.5,
        window_to_wall_ratio=0.25,
        ach_total=0.7,
        internal_gains_W_per_m2=5.0,
        thermal_mass_kJ_per_m2K=200.0,
        T_indoor_setpoint=20.0,
    ),
    "commercial": BuildingArchetype(
        floor_area_m2=40_000.0,
        volume_m3=100_000.0,
        envelope_area_m2=70_000.0,
        U_wall_W_per_m2K=0.8,
        shgc=0.4,
        window_to_wall_ratio=0.35,
        ach_total=0.8,
        internal_gains_W_per_m2=12.0,
        thermal_mass_kJ_per_m2K=250.0,
        T_indoor_setpoint=20.0,
    ),
    "public": BuildingArchetype(
        floor_area_m2=30_000.0,
        volume_m3=90_000.0,
        envelope_area_m2=60_000.0,
        U_wall_W_per_m2K=0.7,
        shgc=0.5,
        window_to_wall_ratio=0.30,
        ach_total=0.6,
        internal_gains_W_per_m2=10.0,
        thermal_mass_kJ_per_m2K=300.0,
        T_indoor_setpoint=20.0,
    ),
    "industrial": BuildingArchetype(
        floor_area_m2=40_000.0,
        volume_m3=200_000.0,
        envelope_area_m2=120_000.0,
        U_wall_W_per_m2K=0.7,
        shgc=0.4,
        window_to_wall_ratio=0.15,
        ach_total=1.5,
        internal_gains_W_per_m2=25.0,
        thermal_mass_kJ_per_m2K=600.0,
        T_indoor_setpoint=16.0,
    ),
    "southern_residential": BuildingArchetype(
        floor_area_m2=40_000.0,
        volume_m3=120_000.0,
        envelope_area_m2=80_000.0,
        U_wall_W_per_m2K=0.9,
        shgc=0.45,
        window_to_wall_ratio=0.35,
        ach_total=0.5,
        internal_gains_W_per_m2=5.0,
        thermal_mass_kJ_per_m2K=140.0,
        T_indoor_setpoint=20.0,
    ),
    "southern_commercial": BuildingArchetype(
        floor_area_m2=40_000.0,
        volume_m3=100_000.0,
        envelope_area_m2=70_000.0,
        U_wall_W_per_m2K=0.9,
        shgc=0.35,
        window_to_wall_ratio=0.40,
        ach_total=0.7,
        internal_gains_W_per_m2=15.0,
        thermal_mass_kJ_per_m2K=160.0,
        T_indoor_setpoint=20.0,
    ),
}
