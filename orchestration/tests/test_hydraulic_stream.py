"""POST /hydraulic/stream — NDJSON 单帧水力后验流测试（S1 T6）。

反馈环已降级：stream 只发射一次校核帧（无迭代帧、无收敛动画）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from orchestration.api.main import app

client = TestClient(app)


def _has_virtual_small() -> bool:
    return (Path("data/derived/virtual-small-001") / "scenario.json").exists()


def test_stream_requires_scenario_id():
    """Empty body returns 422."""
    resp = client.post("/hydraulic/stream", json={})
    assert resp.status_code == 422


def test_stream_missing_scenario_returns_error_line():
    """Unknown scenario yields an NDJSON error line, not a hang."""
    resp = client.post(
        "/hydraulic/stream", json={"scenarioId": "does-not-exist-xyz"}
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/x-ndjson")
    lines = [json.loads(ev) for ev in resp.text.strip().splitlines()]
    assert lines and lines[-1]["type"] == "error"


@pytest.mark.slow
def test_stream_real_single_frame():
    """Real virtual-small-001: start → exactly one iteration → done."""
    if not _has_virtual_small():
        pytest.skip("virtual-small-001 scenario not present")

    resp = client.post(
        "/hydraulic/stream",
        json={"scenarioId": "virtual-small-001"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/x-ndjson")

    events = [json.loads(ev) for ev in resp.text.strip().splitlines()]
    types = [e["type"] for e in events]

    assert types[0] == "start", "stream must begin with a start event"
    assert types[-1] == "done", "stream must end with a done event"
    assert events[0]["scenarioId"] == "virtual-small-001"
    assert events[0]["pipeCount"] > 0

    # 单帧：恰一次 iteration（无迭代帧）
    iterations = [e for e in events if e["type"] == "iteration"]
    assert len(iterations) == 1, "stream must emit exactly one validation frame"
    it = iterations[0]
    assert it["iteration"] == 0
    assert it["solveTimeS"] >= 0
    assert len(it["pipes"]) == events[0]["pipeCount"]
    first = it["pipes"][0]
    assert "from" in first and "flowMw" in first and "isViolating" in first

    done = events[-1]
    assert isinstance(done["isFeasible"], bool)
    assert done["iterations"] == 1
    assert done["totalPumpPowerKw"] >= 0.0
    assert isinstance(done["criticalPath"], list)
