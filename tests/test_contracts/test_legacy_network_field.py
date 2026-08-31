"""Task 1 — per_zone_remaining_capacity_mw 可选字段。"""

from contracts.scenario import LegacyNetworkConfig


def test_per_zone_field_defaults_to_none():
    cfg = LegacyNetworkConfig(pipes=[], max_heat_transfer_mw=100.0, supply_temp_c=95.0)
    assert cfg.per_zone_remaining_capacity_mw is None


def test_per_zone_field_roundtrip():
    cfg = LegacyNetworkConfig(
        pipes=[],
        max_heat_transfer_mw=100.0,
        supply_temp_c=95.0,
        is_looped=True,
        per_zone_remaining_capacity_mw=[182.3, 95.6],
    )
    loaded = LegacyNetworkConfig.model_validate_json(cfg.model_dump_json())
    assert loaded.per_zone_remaining_capacity_mw == [182.3, 95.6]
