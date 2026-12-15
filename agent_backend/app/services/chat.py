"""对话门面服务（对应原 AgentFacadeService + ChatOrchestratorService.chat/generateGreeting）。

chat 走 LangGraph 状态图；generateGreeting 是独立流程（历史问候 + 关键词提取 + 搜索 5 首）。
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import llm, tools
from app.cache_store import RedisCache
from app.graph.builder import build_chat_graph
from app.graph.prompts import GREETING_KEYWORDS_PROMPT, GREETING_PROMPT
from app.models import AgentConversation
from app.schemas import AgentReply
from app.store import find_user_by_music_user_id, save_conversation

log = logging.getLogger(__name__)

_graph = None


def _get_graph():
    global _graph
    if _graph is None:
        _graph = build_chat_graph()
    return _graph


def chat(session: Session, cache: RedisCache, message: str, user_id: int) -> AgentReply:
    """对话主入口：跑状态图，最终状态转 AgentReply。"""
    final_state = _get_graph().invoke(
        {"user_id": user_id, "message": message},
        config={"configurable": {"session": session, "cache": cache}},
    )
    return AgentReply(
        reply=final_state.get("reply", ""),
        songs=final_state.get("songs", []),
        song_id=final_state.get("song_id"),
        action=final_state.get("action"),
        new_user_id=final_state.get("new_user_id"),
        new_nickname=final_state.get("new_nickname"),
    )


def generate_greeting(session: Session, cache: RedisCache, user_id: int) -> AgentReply:
    """个性化开场白：历史 → 问候语 → 关键词 → 搜 5 首 → 存 assistant 消息。"""
    user = find_user_by_music_user_id(session, user_id)
    history_rows: list[AgentConversation] = []
    if user is not None:
        history_rows = list(
            session.scalars(
                select(AgentConversation)
                .where(AgentConversation.user_id == user.id)
                .order_by(AgentConversation.created_at.desc(), AgentConversation.id.desc())
                .limit(10)
            ).all()
        )

    history_text = (
        "这是新用户，没有历史记录"
        if not history_rows
        else "\n".join(f"{c.role}: {c.content}" for c in history_rows)
    )

    greeting = llm.generate(GREETING_PROMPT.format(history=history_text))
    keywords = llm.generate(GREETING_KEYWORDS_PROMPT.format(history=history_text)).strip()

    songs = tools.search_songs(session, cache, keywords, user_id)
    limited = songs[:5]

    save_conversation(session, cache, user_id, "assistant", greeting)

    return AgentReply(reply=greeting, songs=limited)
