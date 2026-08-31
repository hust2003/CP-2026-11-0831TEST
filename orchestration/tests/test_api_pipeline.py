"""orchestration.api.routes.pipeline — /pipeline/run 一键端点测试。

注意：client 用 ``with TestClient(app)`` 持久 portal fixture（同
test_api_mpc 先例）——starlette 在无 ``with`` 块时每次请求新建并销毁
portal，``asyncio.create_task`` 的后台任务根本不会执行，测试会假绿。
"""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from orchestration.api.main import app


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    """持久 portal 的测试客户端——保活后台任务（asyncio.create_task）。"""
    with TestClient(app) as c:
        yield c


def test_pipeline_run_returns_run_id(client: TestClient) -> None:
    """POST /pipeline/run → 202 + run_id（后台任务启动）。"""
    resp = client.post(
        "/pipeline/run",
        json={"scenario_id": "missing-001", "stages": {}},
    )
    assert resp.status_code == 202
    body = resp.json()
    assert "run_id" in body


def test_pipeline_status_missing_run_404(client: TestClient) -> None:
    resp = client.get("/pipeline/status/nonexistent")
    assert resp.status_code == 404


def test_pipeline_status_reports_progress(client: TestClient) -> None:
    """run 后 status 可轮询——且后台任务真正执行到终态。

    missing-001 场景不存在 → investment 阶段立即 failed（run_pipeline
    内部捕获 FileNotFoundError），轮询应观测到终态而非一直 running。
    """
    resp = client.post("/pipeline/run", json={"scenario_id": "missing-001", "stages": {}})
    run_id = resp.json()["run_id"]
    for _ in range(50):
        status = client.get(f"/pipeline/status/{run_id}")
        body = status.json()
        if body["status"] in ("done", "failed"):
            break
        time.sleep(0.2)
    assert status.status_code == 200
    assert body["status"] in ("done", "failed")  # 终态——后台任务确实执行了
    assert "stages" in body
