"""意图分类（对应原 IntentClassifierService，规则优先 + 短消息 LLM 兜底）。

规则判断顺序与原版完全一致（顺序短路影响结果）：
  GREETING → PLAYER_CONTROL → LOGOUT → SWITCH_ACCOUNT → MUSIC_MEMORY
  → KNOWLEDGE → PLAY_BY_INDEX → SEARCH → PLAY_BY_KEYWORD
  → (<20字且有历史) LLM 兜底 / (<20字无历史) CHAT / UNKNOWN
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Callable

from app.graph import intents
from app.graph.prompts import CONTEXT_CLASSIFY_PROMPT

log = logging.getLogger(__name__)

# Java Pattern ".*?(?:第)?(\d+)(?:首|个|条).*?" + matches() → Python fullmatch
INDEX_PATTERN = re.compile(r".*?(?:第)?(\d+)(?:首|个|条).*?")


@dataclass
class IntentResult:
    type: str
    text: str
    index: int | None = None


def classify(
    message: str | None,
    conversation_history: str | None,
    generate_fn: Callable[[str], str],
) -> IntentResult:
    if not message or not message.strip():
        return IntentResult(intents.UNKNOWN, "")

    text = message.strip()

    # 明确的意图，不需要上下文（顺序与原版一致）
    if is_greeting(text):
        return IntentResult(intents.GREETING, text)

    if is_player_control_intent(text):
        return IntentResult(intents.PLAYER_CONTROL, text)

    if is_logout_intent(text):
        return IntentResult(intents.LOGOUT, text)

    if is_switch_account_intent(text):
        return IntentResult(intents.SWITCH_ACCOUNT, text)

    if is_music_memory_intent(text):
        return IntentResult(intents.MUSIC_MEMORY, text)

    if is_knowledge_intent(text):
        return IntentResult(intents.KNOWLEDGE, text)

    match = INDEX_PATTERN.fullmatch(text)
    if match and is_play_intent(text):
        return IntentResult(intents.PLAY_BY_INDEX, text, int(match.group(1)))

    if is_search_intent(text):
        return IntentResult(intents.SEARCH, text)

    if is_play_intent(text):
        return IntentResult(intents.PLAY_BY_KEYWORD, text)

    # 简短或模糊的消息，用 AI 结合上下文判断
    if len(text) < 20 and conversation_history:
        return classify_with_context(text, conversation_history, generate_fn)

    if len(text) < 20:
        return IntentResult(intents.CHAT, text)

    return IntentResult(intents.UNKNOWN, text)


def classify_with_context(
    message: str, conversation_history: str, generate_fn: Callable[[str], str]
) -> IntentResult:
    # 先检查简单肯定/否定回复
    if is_affirmative_response(message):
        return IntentResult(intents.CHAT, message)
    if is_negative_response(message):
        return IntentResult(intents.CHAT, message)

    prompt = CONTEXT_CLASSIFY_PROMPT.format(history=conversation_history, message=message)
    result = generate_fn(prompt).strip().upper()
    log.info("[IntentLLM] 上下文分类结果: %s", result)

    if result == "SEARCH":
        return IntentResult(intents.SEARCH, message)
    if result == "PLAY_BY_INDEX":
        match = INDEX_PATTERN.fullmatch(message)
        if match:
            return IntentResult(intents.PLAY_BY_INDEX, message, int(match.group(1)))
        # 纯数字
        try:
            return IntentResult(intents.PLAY_BY_INDEX, message, int(message))
        except ValueError:
            return IntentResult(intents.CHAT, message)
    if result == "PLAY_BY_KEYWORD":
        return IntentResult(intents.PLAY_BY_KEYWORD, message)
    return IntentResult(intents.CHAT, message)


# ---------- 肯定/否定回复词表（与原版一致） ----------

_AFFIRMATIVE = {
    "好的", "好", "可以", "行", "嗯", "嗯嗯", "ok", "okay",
    "是的", "对", "对的", "没问题", "👌", "✅",
}
_NEGATIVE = {
    "不用了", "不用", "算了", "不要", "不", "换一个",
    "不喜欢", "不想", "no", "nope", "❌",
}


def is_affirmative_response(text: str) -> bool:
    return text.lower().strip() in _AFFIRMATIVE


def is_negative_response(text: str) -> bool:
    return text.lower().strip() in _NEGATIVE


# ---------- 各意图规则（与原版逐条对应） ----------

def is_greeting(text: str) -> bool:
    return text in ("你好", "您好") or text.lower() in ("hi", "hello")


def is_search_intent(text: str) -> bool:
    return (
        "推荐" in text or "找歌" in text
        or "搜索" in text or "来点" in text
        or "想听" in text or "给我" in text
        or "听歌" in text or "放歌" in text
        or (text.endswith("歌") and len(text) <= 10)
        or re.search(r"[中日英粤韩]文歌", text) is not None
        or re.search(r"[中日英粤韩]语歌", text) is not None
        or "欧美歌" in text or "流行歌" in text
        or "摇滚" in text or "民谣" in text
        or "说唱" in text or "古风" in text
    )


def is_play_intent(text: str) -> bool:
    if is_search_intent(text):
        return False
    return "播放" in text or "放" in text


def is_logout_intent(text: str) -> bool:
    lower = text.lower()
    return (
        "退出登录" in text or "登出" in text
        or "退出账号" in text or "注销" in text
        or "logout" in lower or "log out" in lower or "sign out" in lower
    )


def is_music_memory_intent(text: str) -> bool:
    return (
        "记得我" in text or "我听过" in text
        or "听歌历史" in text or "播放记录" in text
        or "听歌记录" in text or "最近听" in text
        or "常听" in text or "偏好" in text
        or "我喜欢什么" in text or "喜欢的歌手" in text
        or "我喜欢的歌" in text or "我的喜好" in text
    )


def is_knowledge_intent(text: str) -> bool:
    return (
        "什么是" in text or "是什么" in text
        or "是谁" in text or "介绍" in text
        or "讲讲" in text or "了解" in text
        or ("知道" in text and "吗" in text)
        or ("告诉我" in text and ("关于" in text or "的" in text))
        or re.search(r"[周陈王李张]\S{1,3}是", text) is not None
        or re.search(r"[R&BrockjazzJ]{2,5}", text) is not None and ("是" in text or "什么" in text)
        or ("风格" in text and "推荐" not in text)
        or "流派" in text or "音乐类型" in text
        or "乐器" in text or "曲风" in text
    )


def is_switch_account_intent(text: str) -> bool:
    lower = text.lower()
    return (
        "切换账号" in text or "换账号" in text
        or "切换用户" in text or "换个账号" in text
        or "登录其他账号" in text
        or "switch account" in lower or "change account" in lower
        or "switch user" in lower
    )


def is_player_control_intent(text: str) -> bool:
    lower = text.lower()
    return (
        "暂停" in text or "停止" in text or "pause" in lower
        or "继续" in text or "resume" in lower or "play" in lower
        or "下一首" in text or "切歌" in text or "next" in lower
        or "上一首" in text or "previous" in lower or "prev" in lower
        or "音量" in text or "声音" in text or "volume" in lower
        or "大声" in text or "小声" in text or "调高" in text or "调低" in text
    )
