"""LLM 封装（对应原 AiConfig 的 OpenAiChatModel + 各服务里的 generate 调用）。

OpenAI 兼容协议（当前指向阿里云百炼 dashscope compatible-mode）。
模型 deepseek-v4.1-flash-1017 是推理模型：思维链在 reasoning_content 里，
langchain 会把最终答案放在 content，本模块只取 content 文本。
"""
from __future__ import annotations

import logging
from functools import lru_cache

from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from app.config import get_settings

log = logging.getLogger(__name__)


@lru_cache
def get_chat_model() -> ChatOpenAI:
    settings = get_settings()
    return ChatOpenAI(
        model=settings.ai_model,
        api_key=settings.ai_api_key,
        base_url=settings.ai_base_url,
        temperature=settings.ai_temperature,
        timeout=settings.ai_timeout_seconds,
        max_retries=1,
    )


def generate(prompt: str) -> str:
    """单轮补全（对应 Java chatLanguageModel.generate(UserMessage.from(prompt))）。

    网络等异常时返回空串并由上层按各自降级逻辑处理（与原版各 try/catch 语义一致）。
    """
    try:
        response = get_chat_model().invoke([HumanMessage(content=prompt)])
        content = response.content
        if isinstance(content, str):
            return content
        return "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    except Exception as e:  # noqa: BLE001
        log.error("LLM 调用失败: %s", e)
        return ""
