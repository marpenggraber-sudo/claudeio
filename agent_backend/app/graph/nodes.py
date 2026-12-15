"""LangGraph 节点（对应原 ChatOrchestratorService 的各 handler，行为逐字移植）。

session / cache 通过 RunnableConfig["configurable"] 传入，不进 State。
"""
from __future__ import annotations

import logging
from typing import Any

from langchain_core.runnables import RunnableConfig
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import llm, tools
from app.cache_store import RedisCache
from app.graph import intents
from app.graph.classify import IntentResult, classify
from app.graph.prompts import (
    GREETING_KEYWORDS_PROMPT,
    GREETING_PROMPT,
    MUSIC_MEMORY_RULES,
    PLAY_KEYWORD_EXTRACT_PROMPT,
    PLAY_KEYWORD_REPLY_RULES,
    SEARCH_DETECT_PROMPT,
    SEARCH_EXTRACT_PROMPT,
    SEARCH_FAIL_SUFFIX,
    SEARCH_REPLY_RULES,
    SWITCH_EXTRACT_PROMPT,
    PLAYER_EXTRACT_PROMPT,
    build_system_prompt,
)
from app.graph.state import ChatState
from app.models import AgentConversation
from app.rag import format_knowledge_context, retrieve_relevant_knowledge
from app.schemas import MusicSongDto
from app.services import history as history_service
from app.store import (
    cache_recommend,
    cache_pending_switch_account,
    clear_pending_switch_account,
    find_user_by_music_user_id,
    get_cached_conversation_history,
    get_pending_switch_account,
    save_conversation,
)

log = logging.getLogger(__name__)


def _ctx(config: RunnableConfig) -> tuple[Session, RedisCache]:
    configurable = (config or {}).get("configurable") or {}
    return configurable["session"], configurable["cache"]


# ---------- 第1/2步：保存消息 + 加载历史 ----------

def prepare(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
    session, cache = _ctx(config)
    user_id, message = state["user_id"], state["message"]
    save_conversation(session, cache, user_id, "user", message)
    return {"history": _load_conversation_history(session, cache, user_id)}


def _load_conversation_history(session: Session, cache: RedisCache, user_id: int) -> str:
    """对应原 loadConversationHistory 的两段式逻辑（含原版不反转的 DB 兜底行为）。"""
    cached = get_cached_conversation_history(session, cache, user_id, 10)
    if cached:
        return "\n".join(f"{m['role']}: {m['content']}" for m in cached)

    user = find_user_by_music_user_id(session, user_id)
    if user is None:
        return "（这是新对话）"
    rows = session.scalars(
        select(AgentConversation)
        .where(AgentConversation.user_id == user.id)
        .order_by(AgentConversation.created_at.desc())
        .limit(10)
    ).all()
    if not rows:
        return "（这是新对话）"
    return "\n".join(f"{r.role}: {r.content}" for r in reversed(rows))


# ---------- 第3/4步：意图分类 + 条件 RAG ----------

def classify_node(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
    session, cache = _ctx(config)
    user_id, message, history = state["user_id"], state["message"], state.get("history", "")

    result = classify(message, history, llm.generate)
    log.info("[AgentIntent] userId=%s, intent=%s, message=%s", user_id, result.type, message)

    # pending-switch 账号存在时强制覆盖为 SWITCH_ACCOUNT
    if get_pending_switch_account(cache, user_id):
        result = IntentResult(intents.SWITCH_ACCOUNT, message)
        log.info("[AgentIntent] userId=%s, pendingSwitchAccount=true, forceIntent=%s", user_id, result.type)

    system_prompt = build_system_prompt(result.type)

    # 条件 RAG：仅 KNOWLEDGE / CHAT / UNKNOWN 触发
    knowledge_context = ""
    if result.type in (intents.KNOWLEDGE, intents.CHAT, intents.UNKNOWN):
        docs = retrieve_relevant_knowledge(session, message, 3)
        knowledge_context = format_knowledge_context(docs)
        if docs:
            log.info("[RAG] 意图=%s, 检索到 %d 条相关知识", result.type, len(docs))

    prompt_with_history = (
        system_prompt + knowledge_context
        + "\n\n对话历史：\n" + history
        + "\n\n当前用户消息：" + message
    )
    return {
        "intent": result.type,
        "intent_index": result.index,
        "system_prompt": system_prompt,
        "prompt_with_history": prompt_with_history,
    }


def route_intent(state: ChatState) -> str:
    intent = state["intent"]
    if intent in (intents.GREETING, intents.CHAT, intents.UNKNOWN, intents.KNOWLEDGE):
        return "llm_direct"
    return {
        intents.SEARCH: "search",
        intents.PLAY_BY_INDEX: "play_by_index",
        intents.PLAY_BY_KEYWORD: "play_by_keyword",
        intents.MUSIC_MEMORY: "music_memory",
        intents.LOGOUT: "logout",
        intents.SWITCH_ACCOUNT: "switch_account",
        intents.PLAYER_CONTROL: "player_control",
    }[intent]


# ---------- 各意图 handler ----------

def llm_direct(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
    """GREETING / CHAT / KNOWLEDGE / UNKNOWN：prompt 直接发给 LLM 一次。"""
    return {"reply": llm.generate(state["prompt_with_history"]), "songs": []}


def music_memory(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
    session, cache = _ctx(config)
    user_id, message, system_prompt = state["user_id"], state["message"], state["system_prompt"]

    recent = history_service.find_recent_history(session, user_id, 30)
    top_artists = history_service.find_top_artists(session, user_id, limit=5)

    if not recent and not top_artists:
        log.info("[MusicMemory] 用户没有听歌记录: userId=%s", user_id)
        return {"reply": "我这里还没有你的听歌记录。", "songs": []}

    recent_lines = "\n".join(
        h.song_name + " - " + h.artist + ("（完整播放）" if h.completed else "")
        for h in recent[:5]
    )
    completed_count = sum(1 for h in recent if h.completed)

    preference_context = (
        f"最近30天播放次数：{len(recent)}\n"
        f"最近30天完整播放次数：{completed_count}\n"
        f"常听歌手：{'、'.join(p.artist for p in top_artists) if top_artists else '暂无'}\n"
        f"最近听过的歌曲：\n{recent_lines if recent_lines.strip() else '暂无'}"
    )

    songs = extract_recent_songs(recent, 5)

    reply = llm.generate(
        system_prompt + "\n用户：" + message
        + "\n\n数据库里的听歌记忆：\n" + preference_context
        + MUSIC_MEMORY_RULES
    )

    if songs:
        cache_recommend(session, cache, user_id, songs)

    return {"reply": reply, "songs": songs}


def extract_recent_songs(rows: list, limit: int) -> list[MusicSongDto]:
    """从播放历史提取最近歌曲（按 DTO 全字段去重，与 Java distinct 一致）。"""
    result: list[MusicSongDto] = []
    seen: set[tuple] = set()
    for h in rows[:limit]:
        dto = MusicSongDto(id=h.song_id, name=h.song_name, artist=h.artist)
        key = (dto.id, dto.name, dto.artist)
        if key in seen:
            continue
        seen.add(key)
        result.append(dto)
    return result


def search(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
    session, cache = _ctx(config)
    user_id, message, system_prompt = state["user_id"], state["message"], state["system_prompt"]
    conversation_history = state.get("history", "")

    # 是否有可用于推荐的播放历史
    has_play_history = history_service.has_recommendation_history(session, user_id)

    # recommend vs search
    request_type = llm.generate(SEARCH_DETECT_PROMPT.format(message=message)).strip().lower()
    log.info("[Recommend] 请求类型: userId=%s, requestType=%s", user_id, request_type)

    # 关键词/数量提取
    extracted = llm.generate(
        SEARCH_EXTRACT_PROMPT.format(
            history=conversation_history if conversation_history.strip() else "（无对话历史）",
            message=message,
        )
    ).strip()
    log.info("[Recommend] AI 提取搜索关键词: userId=%s, extracted=%s", user_id, extracted)

    keywords, limit = _parse_keywords_limit(extracted)
    recommendation_constraint = extract_recommendation_constraint(message)

    # recommend + generic → 个性化/默认关键词
    user_preference_context = ""
    if request_type == "recommend" and keywords.lower() == "generic":
        if recommendation_constraint:
            keywords = recommendation_constraint
        elif has_play_history:
            recommend_keywords = history_service.get_recommendation_keywords(session, user_id)
            if recommend_keywords:
                keywords = recommend_keywords[0]
                top_artists = history_service.find_top_artists(session, user_id, limit=3)
                user_preference_context = "用户最喜欢的艺术家：" + "、".join(p.artist for p in top_artists)
            else:
                keywords = "热门音乐"
        else:
            keywords = "热门音乐"

    log.info("[Recommend] 最终搜索关键词: userId=%s, keywords=%s, limit=%s", user_id, keywords, limit)

    songs = tools.search_songs(session, cache, keywords, user_id)
    log.info("[Recommend] 搜索完成: userId=%s, keywords=%s, resultCount=%s", user_id, keywords, len(songs))

    if not songs:
        reply = llm.generate(
            system_prompt + "\n用户：" + message
            + "\n\n搜索关键词：" + keywords
            + "\n搜索结果：未找到歌曲或音乐服务暂时不可用"
            + "\n\n" + SEARCH_FAIL_SUFFIX
        )
        return {"reply": reply, "songs": []}

    # 过滤最近完整听过的 20 首（推荐多样性）
    recent_song_ids = history_service.get_recent_song_ids(session, user_id, 20)
    filtered = [s for s in songs if s.id not in recent_song_ids]
    if not filtered:
        log.info("[Recommend] 过滤后无可用歌曲，使用原始结果: userId=%s", user_id)
        filtered = songs

    limited = filtered[:limit]
    cache_recommend(session, cache, user_id, limited)

    reply_prompt = (
        system_prompt + "\n用户：" + message
        + "\n\n搜索关键词：" + keywords
        + "\n找到的歌曲数量：" + str(len(limited))
    )
    if user_preference_context:
        reply_prompt += "\n\n" + user_preference_context
    if recommendation_constraint:
        reply_prompt += "\n\n用户本次明确要求：" + recommendation_constraint
    reply_prompt += SEARCH_REPLY_RULES

    reply = llm.generate(reply_prompt)
    log.info("[Recommend] agent 推荐回复: userId=%s", user_id)
    return {"reply": reply, "songs": limited}


def _parse_keywords_limit(extracted: str) -> tuple[str, int]:
    """解析 关键词|数量 协议（数量上限 20，默认 5）。"""
    limit = 5
    if "|" in extracted:
        parts = extracted.split("|")
        keywords = parts[0].strip()
        try:
            limit = min(int(parts[1].strip()), 20)
        except ValueError:
            log.warning("无法解析数量，使用默认值5")
        return keywords, limit
    return extracted, limit


def extract_recommendation_constraint(message: str | None) -> str:
    """语言/心情约束提取（与原版逐条一致）。"""
    text = (message or "").strip()
    language = ""
    if any(k in text for k in ("中文", "华语", "國語", "国语", "普通话")):
        language = "中文歌"
    elif "粤语" in text:
        language = "粤语歌"
    elif "日语" in text or "日文" in text:
        language = "日语歌"
    elif "英文" in text or "欧美" in text:
        language = "英文歌"

    mood = ""
    if any(k in text for k in ("心情不好", "伤感", "难过", "emo")):
        mood = "伤感"
    elif any(k in text for k in ("开心", "轻松", "治愈")):
        mood = "治愈"

    if not language and not mood:
        return ""
    if not language:
        return mood + "歌曲"
    return (mood or "") + language


def play_by_index(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
    session, cache = _ctx(config)
    user_id, system_prompt = state["user_id"], state["system_prompt"]
    index = state.get("intent_index")

    # 防御：索引缺失按越界处理（原版此处会因自动拆箱抛异常，这里兜底为友好回复）
    song_id = tools.get_song_from_cache(session, cache, index if isinstance(index, int) else -1, user_id)
    if song_id is None:
        return {
            "reply": "缓存里没有你要的那一首，请先让我搜索一组歌曲。",
            "songs": [], "song_id": None,
        }
    reply = llm.generate(
        system_prompt + f"\n用户：播放第{index}首。"
        + "\n\n重要规则：只回复一句话，简短告知正在播放。"
    )
    return {
        "reply": reply,
        "songs": [MusicSongDto(id=song_id, name="缓存歌曲", artist="Unknown")],
        "song_id": song_id,
    }


def play_by_keyword(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
    session, cache = _ctx(config)
    user_id, message, system_prompt = state["user_id"], state["message"], state["system_prompt"]

    extracted = llm.generate(PLAY_KEYWORD_EXTRACT_PROMPT.format(message=message)).strip()
    keywords, limit = _parse_keywords_limit(extracted)
    log.info("[PlayByKeyword] 搜索关键词: userId=%s, keywords=%s, limit=%s", user_id, keywords, limit)

    songs = tools.search_songs(session, cache, keywords, user_id)
    if not songs:
        reply = llm.generate(
            system_prompt + "\n用户：" + message
            + "\n\n搜索关键词：" + keywords
            + "\n搜索结果：未找到歌曲或音乐服务暂时不可用"
            + "\n\n" + SEARCH_FAIL_SUFFIX
        )
        return {"reply": reply, "songs": []}

    limited = songs[:limit]
    reply = llm.generate(
        system_prompt + "\n用户：" + message
        + "\n\n搜索关键词：" + keywords
        + "\n找到的歌曲数量：" + str(len(limited))
        + PLAY_KEYWORD_REPLY_RULES
    )
    return {"reply": reply, "songs": limited}


def logout(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
    cache = _ctx(config)[1]
    tools.logout(cache, state["user_id"])
    reply = llm.generate(state["system_prompt"] + "\n用户要求退出登录。\n请简短告知用户已成功退出。")
    return {"reply": reply, "songs": [], "action": "logout"}


def switch_account(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
    session, cache = _ctx(config)
    user_id, message = state["user_id"], state["message"]

    extracted = llm.generate(SWITCH_EXTRACT_PROMPT.format(message=message)).strip()

    try:
        pending = get_pending_switch_account(cache, user_id)
        account = _extract_field(extracted, "account")
        password = _extract_field(extracted, "password")

        # 鲁棒性补丁（相对原版的唯一偏差）：推理模型可能不严格守提取协议
        # （如把 "pw_bob" 提取成 password:bob）。提取结果若不是原消息子串，
        # 视为提取失败，回退到原版的消息启发式提取，协议本身不变。
        if account and account not in message:
            account = None
        if password and password not in message:
            password = None

        if _is_missing(account) and pending and not _contains_account_hint(message):
            account = pending

        if _is_missing(account):
            return {"reply": "请先告诉我你要切换到哪个账号。", "songs": []}

        user = find_user_by_music_user_id(session, user_id)
        current_account = user.account if user is not None else None
        if current_account == account:
            clear_pending_switch_account(cache, user_id)
            return {"reply": "你当前已经是这个账号，不需要切换。", "songs": []}

        if _is_missing(password):
            if not _contains_account_hint(message) and pending:
                password = _extract_password_from_message(message)

        if _is_missing(password):
            cache_pending_switch_account(cache, user_id, account)
            return {"reply": "请把这个账号的密码发给我。", "songs": []}

        result = tools.switch_account(session, cache, account, password, user_id)

        if result.startswith("error:"):
            error = result[len("error:"):]
            cache_pending_switch_account(cache, user_id, account)
            return {"reply": f"切换失败：{error}。请重新发一次密码。", "songs": []}

        parts = result[len("success:"):].split(":", 1)
        new_user_id = int(parts[0])
        new_nickname = parts[1]
        clear_pending_switch_account(cache, user_id)
        return {
            "reply": f"已经切换到 {new_nickname}。",
            "songs": [],
            "action": "switch_account",
            "new_user_id": new_user_id,
            "new_nickname": new_nickname,
        }
    except Exception as e:  # noqa: BLE001
        log.error("解析账号密码失败: %s", e)
        return {"reply": "请按“账号 + 密码”的格式重新发我。", "songs": []}


def _extract_field(extracted: str, field: str) -> str | None:
    prefix = field + ":"
    for part in extracted.split(","):
        trimmed = part.strip()
        if trimmed.startswith(prefix):
            return trimmed[len(prefix):].strip()
    return None


def _contains_account_hint(message: str) -> bool:
    return "账号" in message or "帐号" in message or "账户" in message or "用户名" in message


def _extract_password_from_message(message: str) -> str:
    text = message.strip()
    if text.startswith("密码"):
        text = text[2:].strip()
    if text.startswith("：") or text.startswith(":"):
        text = text[1:].strip()
    if text.startswith("密码"):
        text = text[2:].strip()
    return text


def _is_missing(value: str | None) -> bool:
    return value is None or not value.strip() or value.lower() in ("missing", "need_input")


def player_control(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
    user_id, message = state["user_id"], state["message"]
    command = llm.generate(PLAYER_EXTRACT_PROMPT.format(message=message)).strip().lower()

    action: str | None = None
    if command == "pause":
        action = tools.pause_music(user_id)
        reply_text = "已暂停播放。"
    elif command == "resume":
        action = tools.resume_music(user_id)
        reply_text = "继续播放。"
    elif command == "next":
        action = tools.play_next(user_id)
        reply_text = "正在播放下一首。"
    elif command == "previous":
        action = tools.play_previous(user_id)
        reply_text = "正在播放上一首。"
    elif command.startswith("volume:"):
        try:
            volume = int(command[len("volume:"):])
            action = tools.set_volume(volume, user_id)
            if action.startswith("error:"):
                reply_text = action[len("error:"):]
                action = None
            else:
                reply_text = f"音量已调整到 {volume}。"
        except ValueError:
            reply_text = "抱歉，我没理解你想调整到多少音量。"
    else:
        reply_text = "抱歉，我没理解你的操作。你可以说暂停、下一首、音量调到50等。"

    return {"reply": reply_text, "songs": [], "action": action}


# ---------- 第7步：保存 AI 回复 ----------

def save_reply(state: ChatState, config: RunnableConfig) -> dict[str, Any]:
    session, cache = _ctx(config)
    save_conversation(session, cache, state["user_id"], "assistant", state.get("reply", ""))
    return {}
