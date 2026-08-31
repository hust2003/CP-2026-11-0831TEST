"""POST /llm/chat 端点的契约测试。"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from orchestration.api.main import app

MOCK_LLM_RESULT = {
    "reply": "Test reply from LLM.",
    "tool_calls": [],
    "finish_reason": "stop",
}

MOCK_LLM_RESULT_WITH_TOOLS = {
    "reply": "Let me check that for you.",
    "tool_calls": [
        {
            "id": "tool_1",
            "type": "function",
            "function": {
                "name": "get_scenario",
                "arguments": '{"id": "test-001"}',
            },
        }
    ],
    "finish_reason": "tool_calls",
}


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


class TestLLMChatSuccess:
    """POST /llm/chat success cases."""

    def test_chat_returns_reply(self, client):
        with patch("orchestration.api.routes.llm._proxy_llm", return_value=MOCK_LLM_RESULT):
            resp = client.post(
                "/llm/chat",
                json={
                    "messages": [{"role": "user", "content": "Hello"}],
                    "model": "claude-sonnet-4-6",
                },
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["reply"] == "Test reply from LLM."
        assert data["finish_reason"] == "stop"
        assert data["tool_calls"] == []

    def test_chat_with_scenario_id(self, client):
        with patch("orchestration.api.routes.llm._proxy_llm", return_value=MOCK_LLM_RESULT):
            resp = client.post(
                "/llm/chat",
                json={
                    "messages": [{"role": "user", "content": "Analyze scenario"}],
                    "model": "claude-sonnet-4-6",
                    "scenario_id": "test-001",
                },
            )
        assert resp.status_code == 200

    def test_chat_with_tool_calls(self, client):
        with patch(
            "orchestration.api.routes.llm._proxy_llm",
            return_value=MOCK_LLM_RESULT_WITH_TOOLS,
        ):
            resp = client.post(
                "/llm/chat",
                json={
                    "messages": [
                        {"role": "user", "content": "Get scenario details"}
                    ],
                    "model": "claude-sonnet-4-6",
                },
            )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["tool_calls"]) == 1
        assert data["finish_reason"] == "tool_calls"

    def test_chat_default_model(self, client):
        with patch("orchestration.api.routes.llm._proxy_llm", return_value=MOCK_LLM_RESULT):
            resp = client.post(
                "/llm/chat",
                json={
                    "messages": [{"role": "user", "content": "Hello"}],
                },
            )
        assert resp.status_code == 200

    def test_chat_multiple_messages(self, client):
        with patch("orchestration.api.routes.llm._proxy_llm", return_value=MOCK_LLM_RESULT):
            resp = client.post(
                "/llm/chat",
                json={
                    "messages": [
                        {"role": "system", "content": "You are helpful."},
                        {"role": "user", "content": "Hello"},
                        {"role": "assistant", "content": "Hi there!"},
                        {"role": "user", "content": "How are you?"},
                    ],
                    "model": "claude-sonnet-4-6",
                },
            )
        assert resp.status_code == 200

    def test_chat_system_message(self, client):
        with patch("orchestration.api.routes.llm._proxy_llm", return_value=MOCK_LLM_RESULT):
            resp = client.post(
                "/llm/chat",
                json={
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are a heating expert.",
                        }
                    ],
                    "model": "claude-sonnet-4-6",
                },
            )
        assert resp.status_code == 200


class TestLLMChatErrors:
    """POST /llm/chat error cases."""

    def test_chat_no_api_key_503(self, client):
        """When _proxy_llm raises 503, the endpoint returns 503."""
        with patch(
            "orchestration.api.routes.llm._proxy_llm",
            side_effect=HTTPException(
                status_code=503,
                detail=(
                    "LLM API key not configured. "
                    "Set LLM_API_KEY environment variable."
                ),
            ),
        ):
            resp = client.post(
                "/llm/chat",
                json={
                    "messages": [{"role": "user", "content": "Hello"}],
                    "model": "claude-sonnet-4-6",
                },
            )
        assert resp.status_code == 503

    def test_chat_missing_messages(self, client):
        resp = client.post(
            "/llm/chat",
            json={"model": "claude-sonnet-4-6"},
        )
        assert resp.status_code == 422

    def test_chat_empty_messages_list(self, client):
        """Empty messages list may be rejected by Pydantic or accepted."""
        with patch("orchestration.api.routes.llm._proxy_llm", return_value=MOCK_LLM_RESULT):
            resp = client.post(
                "/llm/chat",
                json={"messages": [], "model": "claude-sonnet-4-6"},
            )
        # Empty list is technically valid per the schema; if endpoint
        # accepts it, it should return 200
        assert resp.status_code in (200, 422)

    def test_chat_invalid_role(self, client):
        """Invalid role in message should be rejected by Pydantic validation."""
        resp = client.post(
            "/llm/chat",
            json={
                "messages": [{"role": "invalid_role", "content": "test"}],
                "model": "claude-sonnet-4-6",
            },
        )
        assert resp.status_code == 422

    def test_chat_empty_body(self, client):
        resp = client.post("/llm/chat", content="")
        assert resp.status_code in (400, 422)
