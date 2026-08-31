"""POST /llm/chat — LLM 代理端点。

将聊天消息代理转发至外部 LLM API。凭据从环境变量读取
（在 docker-compose.yml 中设置），绝不暴露至浏览器。

完整函数调用循环、工具注册表和场景感知上下文注入
推迟至 Sprint 4–5。
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, HTTPException

from orchestration.api.schemas import (
    LLMRequest,
    LLMResponse,
)

router = APIRouter(tags=["llm"])


def _proxy_llm(messages: list[dict[str, Any]], model: str) -> dict[str, Any]:
    """Proxy messages to the configured LLM API.

    Extracted as a module-level function so tests can mock it.

    Sprint 2–3: returns a canned response if no API key is configured.
    Sprint 4–5: full Anthropic/OpenAI API proxy with tool calling.
    """
    api_key = os.environ.get("LLM_API_KEY")

    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="LLM API key not configured. Set LLM_API_KEY environment variable.",
        )

    # Sprint 4–5: implement actual API call
    # For now, return a placeholder response
    return {
        "reply": "LLM integration is deferred to Sprint 4–5. "
                 "The /llm/chat endpoint is operational as a proxy skeleton.",
        "tool_calls": [],
        "finish_reason": "stop",
    }


@router.post("/llm/chat", response_model=LLMResponse)
async def llm_chat(req: LLMRequest) -> LLMResponse:
    """Proxy chat messages to the configured LLM.

    Credentials are read from ``LLM_API_KEY`` and ``LLM_API_BASE`` env vars.
    The browser never sees these credentials.
    """
    try:
        result = _proxy_llm(
            [m.model_dump() for m in req.messages],
            req.model,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"LLM proxy error: {str(e)}",
        ) from e

    return LLMResponse(
        reply=result["reply"],
        tool_calls=result.get("tool_calls", []),
        finish_reason=result.get("finish_reason", "stop"),
    )
