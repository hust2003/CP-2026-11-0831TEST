"""is_city_composed 完整性口径测试——npz 缺失不算 composed。"""

from pathlib import Path

from composer.pipeline import is_city_composed


def _make_complete(city_dir: Path, city: str) -> None:
    city_dir.mkdir(parents=True, exist_ok=True)
    (city_dir / f"{city}.gpkg").write_bytes(b"gpkg")
    (city_dir / f"{city}_meta.json").write_text("{}")
    (city_dir / f"{city}.npz").write_bytes(b"npz")


def test_complete_output_is_composed(tmp_path: Path) -> None:
    _make_complete(tmp_path / "西安", "西安")
    assert is_city_composed("西安", out_dir=str(tmp_path))


def test_missing_npz_not_composed(tmp_path: Path) -> None:
    """gpkg+meta 存在但 npz 缺失 → 不算 composed（无法进入规划管线）。"""
    city_dir = tmp_path / "成都"
    city_dir.mkdir()
    (city_dir / "成都.gpkg").write_bytes(b"gpkg")
    (city_dir / "成都_meta.json").write_text("{}")
    assert not is_city_composed("成都", out_dir=str(tmp_path))


def test_empty_npz_not_composed(tmp_path: Path) -> None:
    city_dir = tmp_path / "乌海"
    city_dir.mkdir()
    (city_dir / "乌海.gpkg").write_bytes(b"gpkg")
    (city_dir / "乌海_meta.json").write_text("{}")
    (city_dir / "乌海.npz").write_bytes(b"")
    assert not is_city_composed("乌海", out_dir=str(tmp_path))
