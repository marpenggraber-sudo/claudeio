"""真 tool-calling Agent（Agent 化路径）。

结构：意图分类做预筛 → SEARCH / PLAY_BY_KEYWORD 分支进入这里的 react 循环，
模型自主调用 @tool 工具（搜索/查歌单）后按规则生成一句话回复。

行为边界（与保真路径的约定）：
  - 关键词/数量不再走单独的 LLM 提取提示词，由模型在循环中自己决定工具参数
  - 推荐/个性化的兜底解析（语言心情约束、偏好关键词）仍在节点代码里完成，
    以任务上下文的形式喂给模型，保证无历史用户也能拿到"热门音乐"等默认行为
  - system 规则沿用原版：只回复一句话、不列举歌名（歌单经 AgentReply.songs 返回前端）
"""
from __future__ import annotations

import logging

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.prebuilt import create_react_agent

from app.agent_tools import SEARCH_TOOLS
from app.graph.prompts import SEARCH_REPLY_RULES
from app.llm import get_chat_model

log = logging.getLogger(__name__)

AGENT_SYSTEM_PROMPT = (
    "你是一个专业的音乐助手。回答要简洁、自然、中文优先。\n"
    "搜索歌曲请调用 search_songs 工具；查看当前歌单请调用 get_cached_recommend 工具。\n"
    "搜索结果会自动缓存并返回给前端展示，你在回复里绝对不要复述歌名。\n"
    + SEARCH_REPLY_RULES
)

_agent = None


def build_music_agent():
    return create_react_agent(
        get_chat_model(),
        SEARCH_TOOLS,
        prompt=AGENT_SYSTEM_PROMPT,
        name="music_search_agent",
    )


def get_music_agent():
    global _agent
    if _agent is None:
        _agent = build_music_agent()
    return _agent


def run_music_agent(task: str, config: dict) -> str:
    """跑一轮工具循环，返回模型最后的文本回复（异常返回空串）。"""
    try:
        result = get_music_agent().invoke(
            {"messages": [HumanMessage(content=task)]},
            config=config,
        )
        for message in reversed(result["messages"]):
            if isinstance(message, AIMessage) and message.content:
                content = message.content
                if isinstance(content, str):
                    return content.strip()
                return "".join(
                    part.get("text", "") for part in content if isinstance(part, dict)
                ).strip()
        return ""
    except Exception as e:  # noqa: BLE001
        log.error("工具循环执行失败: %s", e)
        return ""
