"""Task 7 — legacy 子命令。"""

import pytest

from composer.legacy_generator import legacy_outputs_exist, resolve_heat_index


def test_legacy_subcommand_registered(monkeypatch, capsys):
    """legacy 子命令注册且 --help 可用。"""
    monkeypatch.setattr("sys.argv", ["composer", "legacy", "--help"])
    with pytest.raises(SystemExit) as exc:
        from composer.cli import main
        main()
    assert exc.value.code == 0
    assert "legacy" in capsys.readouterr().out


def test_resolve_heat_index_normalizes_climate_subzone():
    """GB 50176 子区号（"1A"/"2B"）归一化到主区后再查表，未知区号回退 55.0。"""
    defaults = {"heat_index_w_per_m2": {"1": 65.0, "2": 55.0, "3": 45.0, "4": 40.0}}
    assert resolve_heat_index(defaults, "1A") == 65.0
    assert resolve_heat_index(defaults, "2B") == 55.0
    assert resolve_heat_index(defaults, "9") == 55.0


def test_legacy_missing_compose_output_exits_1(monkeypatch, capsys, tmp_path):
    """compose 产物缺失 → exit 1 + stderr 提示（主要 UX 错误路径）。"""
    monkeypatch.setattr(
        "sys.argv",
        ["composer", "legacy", "不存在的城", "--city-dir", str(tmp_path)],
    )
    with pytest.raises(SystemExit) as exc:
        from composer.cli import main
        main()
    assert exc.value.code == 1
    assert "compose output not found" in capsys.readouterr().err


def test_legacy_outputs_exist_requires_both_files_nonempty(tmp_path):
    """skip 守卫：meta 与 gpkg 需同时存在且非空（镜像 is_city_composed）。"""
    city_dir = tmp_path / "某城"
    city_dir.mkdir()
    meta = city_dir / "某城_legacy_meta.json"
    gpkg = city_dir / "某城_legacy_network.gpkg"
    assert legacy_outputs_exist(city_dir, "某城") is False   # 全缺
    meta.write_text("{}", encoding="utf-8")
    assert legacy_outputs_exist(city_dir, "某城") is False   # 只有 meta
    gpkg.write_text("", encoding="utf-8")
    assert legacy_outputs_exist(city_dir, "某城") is False   # gpkg 空文件
    gpkg.write_text("x", encoding="utf-8")
    assert legacy_outputs_exist(city_dir, "某城") is True    # 两者非空


def test_legacy_skip_when_outputs_complete(monkeypatch, capsys, tmp_path):
    """meta + gpkg 均存在且非空 → skip（exit 0）。"""
    city = "完全城"
    city_dir = tmp_path / city
    city_dir.mkdir()
    (city_dir / f"{city}_meta.json").write_text("{}", encoding="utf-8")
    (city_dir / f"{city}_legacy_meta.json").write_text("{}", encoding="utf-8")
    (city_dir / f"{city}_legacy_network.gpkg").write_text("x", encoding="utf-8")
    monkeypatch.setattr(
        "sys.argv",
        ["composer", "legacy", city, "--city-dir", str(tmp_path)],
    )
    with pytest.raises(SystemExit) as exc:
        from composer.cli import main
        main()
    assert exc.value.code == 0
    assert "already generated" in capsys.readouterr().err


def test_legacy_command_writes_meta_summary(monkeypatch, capsys, tmp_path):
    """legacy 命令收尾 → {city}_meta.json 写入 legacy_network 摘要。"""
    import json

    import numpy as np

    from composer.legacy_generator import CalibrationInput

    city_dir = tmp_path / "西安"
    city_dir.mkdir()
    (city_dir / "西安_meta.json").write_text(
        json.dumps({"city": "西安", "n_buildings": 3, "random_seed": 1}),
        encoding="utf-8",
    )
    np.savez(
        city_dir / "西安.npz",
        centroids=np.array([[1.0, 1.0], [2.0, 1.0]]),
        floor_area=np.array([500.0, 800.0]),
        is_heated=np.array([True, True]),
        zone_id=np.array([0, 1]),
    )

    # 避免查真实 CNKI 库；KMeans 与二级网几何单测已覆盖，此处替换
    monkeypatch.setattr(
        "composer.legacy_generator.build_calibration",
        lambda city: CalibrationInput(source="virtual", assumptions=[]),
    )
    monkeypatch.setattr(
        "composer.legacy_generator._place_substations",
        lambda *a, **k: [{"id": "s1", "zoneId": 0, "capacityMW": 5.0,
                          "isExisting": True, "replacementValueCNY": 1.0,
                          "centroid_lon": 1.0, "centroid_lat": 1.0}],
    )
    monkeypatch.setattr(
        "composer.legacy_generator._build_secondary_pipes", lambda *a, **k: []
    )
    monkeypatch.setattr(
        "sys.argv",
        ["composer", "legacy", "西安", "--city-dir", str(tmp_path)],
    )

    from composer.cli import main
    main()  # 成功路径正常返回（skip/失败路径才 sys.exit）

    meta = json.loads((city_dir / "西安_meta.json").read_text(encoding="utf-8"))
    assert meta["legacy_network"]["n_substations"] == 1
    # K=2 双线：2 边 × ~111.3 km（质心 (1,1)-(2,1) 经 UTM 投影，1° 经度 ≈ 111 km）
    assert meta["legacy_network"]["primary_pipes_km"] == pytest.approx(222.6, rel=0.02)
