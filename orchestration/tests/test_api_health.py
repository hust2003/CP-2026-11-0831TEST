"""GET /health 端点的契约测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from orchestration.api.main import app

client = TestClient(app)


def test_health_returns_ok() -> None:
    """GET /health returns 200 with status ok."""
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data == {"status": "ok"}


def test_health_is_json() -> None:
    """GET /health returns JSON content-type."""
    resp = client.get("/health")
    assert "application/json" in resp.headers["content-type"]


def test_health_no_query_params_ignored() -> None:
    """GET /health ignores extra query parameters."""
    resp = client.get("/health?foo=bar")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_health_post_method_not_allowed() -> None:
    """POST /health returns 405 Method Not Allowed."""
    resp = client.post("/health")
    assert resp.status_code == 405


def test_health_put_method_not_allowed() -> None:
    """PUT /health returns 405 Method Not Allowed."""
    resp = client.put("/health")
    assert resp.status_code == 405


def test_health_delete_method_not_allowed() -> None:
    """DELETE /health returns 405 Method Not Allowed."""
    resp = client.delete("/health")
    assert resp.status_code == 405
