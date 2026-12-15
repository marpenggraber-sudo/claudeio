"""LLM 可调用的工具集（@tool 注册，供真 tool-calling Agent 使用）。

与 app/tools.py 的区别：
  - tools.py：普通函数，由 LangGraph 节点按意图分支**手动**调用（行为保真路径）
  - agent_tools.py：@tool 包装，函数签名/描述会注册给 LLM，由模型在工具循环中
    **自主**决定调用时机与参数（Agent 化路径）

session/cache/user_id 通过 RunnableConfig["configurable"] 注入（@tool 会把
RunnableConfig 参数从 schema 中排除，不会暴露给模型）。
当前 SEARCH / PLAY_BY_KEYWORD 分支绑定了其中音乐搜索相关的子集；
其余工具注册在此备用（如后续做全量 Agent 化）。
"""
from __future__ import annotations

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from sqlalchemy.orm import Session

from app import netease
from app.cache_store import RedisCache
from app.schemas import MusicSongDto
from app.store import get_cached_recommend as _get_cached_recommend
from app.store import get_auth_cookie
from app.tools import logout as _logout
from app.tools import search_and_filter
from app.tools import switch_account as _switch_account


def _ctx(config: RunnableConfig) -> tuple[Session, RedisCache, int]:
    configurable = (config or {}).get("configurable") or {}
    return configurable["session"], configurable["cache"], configurable["user_id"]


def _format_songs(songs: list[MusicSongDto]) -> str:
    if not songs:
        return "未找到歌曲"
    return "\n".join(f"{i}. {s.name} - {s.artist}" for i, s in enumerate(songs, 1))


@tool
def search_songs(keywords: str, limit: int = 5, config: RunnableConfig = None) -> str:
    """根据关键词搜索歌曲并缓存为用户的当前歌单。

    关键词可以是歌名、歌手、场景（健身/跑步/睡觉/开车）、风格（流行/摇滚/民谣）、
    心情（伤感/治愈）或语言（中文歌/粤语歌/英文歌）等。
    limit 为返回歌曲数量，1-20 之间，用户没说就用 5。
    搜索结果会自动缓存，用户之后说"播放第N首"时按序号取的就是这份列表。
    """
    session, cache, user_id = _ctx(config)
    limit = max(1, min(int(limit), 20))
    songs = search_and_filter(session, cache, keywords, user_id, limit)
    return _format_songs(songs)


@tool
def get_cached_recommend(config: RunnableConfig = None) -> str:
    """查看当前用户的缓存歌单（最近一次搜索/推荐的歌曲列表，带序号）。

    当用户问"现在列表里有什么歌"或需要确认序号对应哪首歌时使用。
    """
    session, cache, user_id = _ctx(config)
    songs = _get_cached_recommend(session, cache, user_id)
    return _format_songs(songs)


@tool
def get_song_from_cache(index: int, config: RunnableConfig = None) -> str:
    """从缓存的歌单里按序号（1 开始）取歌曲 ID，用于"播放第N首"。"""
    session, cache, user_id = _ctx(config)
    songs = get_cached_recommend(session, cache, user_id)
    if index < 1 or index > len(songs):
        return f"序号 {index} 超出范围，当前歌单共 {len(songs)} 首"
    song = songs[index - 1]
    return f"歌曲ID: {song.id}，歌名: {song.name}，歌手: {song.artist}"


@tool
def get_play_url(song_id: int, config: RunnableConfig = None) -> str:
    """获取歌曲的播放链接（无损音质）。song_id 为网易云歌曲 ID。"""
    session, cache, user_id = _ctx(config)
    cookie = get_auth_cookie(session, cache, user_id)
    if cookie is None:
        return "用户未登录网易云账号，无法获取播放链接"
    url = netease.get_play_url(song_id, cookie)
    return url if url else "未获取到播放链接（可能无版权或下架）"


@tool
def logout(config: RunnableConfig = None) -> str:
    """退出用户当前的登录状态。"""
    _session, cache, user_id = _ctx(config)
    return _logout(cache, user_id)


@tool
def switch_account(account: str, password: str, config: RunnableConfig = None) -> str:
    """切换到另一个本应用账号。account 为账号名，password 为密码。"""
    session, cache, user_id = _ctx(config)
    return _switch_account(session, cache, account, password, user_id)


@tool
def pause_music(config: RunnableConfig = None) -> str:
    """暂停当前播放的音乐。"""
    _session, _cache, user_id = _ctx(config)
    return "pause_music"


@tool
def resume_music(config: RunnableConfig = None) -> str:
    """继续播放当前音乐。"""
    _session, _cache, user_id = _ctx(config)
    return "resume_music"


@tool
def play_next(config: RunnableConfig = None) -> str:
    """播放下一首歌曲。"""
    _session, _cache, user_id = _ctx(config)
    return "play_next"


@tool
def play_previous(config: RunnableConfig = None) -> str:
    """播放上一首歌曲。"""
    _session, _cache, user_id = _ctx(config)
    return "play_previous"


@tool
def set_volume(volume: int, config: RunnableConfig = None) -> str:
    """调整播放音量，volume 范围 0-100。"""
    _session, _cache, user_id = _ctx(config)
    if volume < 0 or volume > 100:
        return "error:音量必须在0-100之间"
    return f"set_volume:{volume}"


# 各分支绑定的工具子集
SEARCH_TOOLS = [search_songs, get_cached_recommend]
