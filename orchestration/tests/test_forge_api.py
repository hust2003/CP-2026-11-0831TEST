"""Tests for POST /scenario/forge — forge 草稿生成端点。

真实路径（single + 西安）用 composer 实际产出；builder 选择与错误路径
用 mock，避免跑完整 MultiZoneBuilder。

skip 策略按依赖数据分粒度：
- test_forge_xian_single_returns_draft 依赖 data/composed/（gitignored，
  西安未 compose 时跳过——与 tests/test_scenario_builder.py 同一模式）；
- 两个 mock 用例依赖 data/derived/xian-001/scenario.json（同样非 git
  追踪，缺失时跳过）；
- 404/422 用例不依赖任何数据，永不跳过。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from contracts import ScenarioModel
from orchestration.api.main import app

CLIENT = TestClient(app)

_HAS_XIAN_COMPOSED = (
    Path(__file__).resolve().parent.parent.parent
    / "data" / "composed" / "city" / "西安" / "西安.npz"
).exists()

_XIAN_SCENARIO_PATH = Path("data/derived/xian-001/scenario.json")
_HAS_XIAN_SCENARIO = _XIAN_SCENARIO_PATH.exists()


class TestForgeScenario:
    """POST /scenario/forge tests."""

    def test_forge_unknown_city_returns_404(self) -> None:
        resp = CLIENT.post("/scenario/forge", json={"city": "不存在的城市"})
        assert resp.status_code == 404
        assert "compose" in resp.json()["detail"]

    @pytest.mark.skipif(not _HAS_XIAN_COMPOSED, reason="西安 not composed")
    def test_forge_xian_single_returns_draft(self) -> None:
        resp = CLIENT.post("/scenario/forge", json={"city": "西安"})
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["scenarioId"] == "xian-001"
        scenario = ScenarioModel.model_validate(data["scenario"])
        assert scenario.meta.id == "xian-001"
        assert len(scenario.spatial.zones) > 0

    @pytest.mark.skipif(not _HAS_XIAN_SCENARIO, reason="xian-001 scenario.json missing")
    def test_forge_default_builder_is_single(self) -> None:
        from thermanexus.forge.scenario_builder import SingleZoneBuilder

        with (
            patch("composer.pipeline.is_city_composed", return_value=True),
            patch(
                "thermanexus.forge.scenario_builder.build_scenario_from_composer",
                side_effect=_draft_factory,
            ) as mock_build,
        ):
            resp = CLIENT.post("/scenario/forge", json={"city": "西安"})
        assert resp.status_code == 200, resp.text
        mock_build.assert_called_once()
        assert mock_build.call_args.kwargs["builder"] is SingleZoneBuilder

    @pytest.mark.skipif(not _HAS_XIAN_SCENARIO, reason="xian-001 scenario.json missing")
    def test_forge_multi_uses_multi_zone_builder(self) -> None:
        from thermanexus.forge.scenario_builder import MultiZoneBuilder

        with (
            patch("composer.pipeline.is_city_composed", return_value=True),
            patch(
                "thermanexus.forge.scenario_builder.build_scenario_from_composer",
                side_effect=_draft_factory,
            ) as mock_build,
        ):
            resp = CLIENT.post("/scenario/forge", json={"city": "西安", "builder": "multi"})
        assert resp.status_code == 200, resp.text
        mock_build.assert_called_once()
        assert mock_build.call_args.kwargs["builder"] is MultiZoneBuilder

    def test_forge_invalid_builder_returns_422(self) -> None:
        resp = CLIENT.post("/scenario/forge", json={"city": "西安", "builder": "steam"})
        assert resp.status_code == 422


def _draft_factory(city: str, builder: type[Any]) -> ScenarioModel:
    """Return a valid ScenarioModel draft from the real xian-001 scenario file.

    Avoids constructing a full ScenarioModel inline (many required nested
    sections).  The saved xian-001 scenario is the canonical draft shape.
    """
    data = json.loads(_XIAN_SCENARIO_PATH.read_text(encoding="utf-8"))
    return ScenarioModel.model_validate(data)
