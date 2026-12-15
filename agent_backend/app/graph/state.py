"""对话状态（LangGraph StateGraph 的 ChatState）。"""
from __future__ import annotations

from typing import TypedDict

from app.schemas import MusicSongDto


class ChatState(TypedDict, total=False):
    user_id: int
    message: str

    # prepare 节点产出
    history: str  # 最近10轮，按 "role: content" 拼接

    # classify 节点产出
    intent: str
    intent_index: int | None
    system_prompt: str
    prompt_with_history: str  # systemPrompt + knowledgeContext + 历史 + 当前消息

    # 各 handler 节点产出
    reply: str
    songs: list[MusicSongDto]
    song_id: int | None
    action: str | None
    new_user_id: int | None
    new_nickname: str | None
