"""工具函数集（对应原 MusicTools @Tool）。

阶段二 LangGraph 编排会直接复用这些函数；它们也可被 future 的真 tool-calling 使用。
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app import netease
from app.cache_store import RedisCache
from app.schemas import MusicSongDto
from app.services import auth
from app.store import get_auth_cookie, cache_recommend, get_cached_recommend

log = logging.getLogger(__name__)


def search_songs(session: Session, cache: RedisCache, keywords: str, music_user_id: int | None) -> list[MusicSongDto]:
    """搜索并写入推荐缓存（与原 MusicTools.searchSongs 一致）。"""
    raw = netease.search_songs_raw(keywords)
    songs: list[MusicSongDto] = []
    for song in raw:
        artists = song.get("artists")
        if artists is None:
            artists = song.get("ar")
        if isinstance(artists, list) and artists:
            artist = "/".join(a.get("name", "Unknown") if isinstance(a, dict) else "Unknown" for a in artists)
        else:
            artist = "Unknown"
        songs.append(
            MusicSongDto(id=song.get("id", 0), name=song.get("name", "Unknown"), artist=artist)
        )
    if music_user_id is not None:
        cache_recommend(session, cache, music_user_id, songs)
    return songs


def get_play_url(session: Session, cache: RedisCache, song_id: int, music_user_id: int | None) -> str | None:
    if music_user_id is None:
        return None
    cookie = get_auth_cookie(session, cache, music_user_id)
    if cookie is None:
        return None
    return netease.get_play_url(song_id, cookie)


def get_song_from_cache(session: Session, cache: RedisCache, index: int, music_user_id: int | None) -> int | None:
    """按 1-based 序号从缓存推荐列表取歌 ID；越界/非法返回 None。"""
    if music_user_id is None or index < 1:
        return None
    songs = get_cached_recommend(session, cache, music_user_id)
    if index > len(songs):
        return None
    return songs[index - 1].id


def logout(cache: RedisCache, music_user_id: int) -> str:
    """只清 Redis auth key（与原版一致，不删 DB cookie）。"""
    cache.delete(f"music:auth:{music_user_id}")
    return "logout_success"


def switch_account(
    session: Session, cache: RedisCache, account: str, password: str, current_user_id: int | None
) -> str:
    """返回协议字符串：success:{userId}:{nickname} / error:{message}（阶段二对话流程使用）。"""
    response = auth.login(session, cache, account, password, "")
    if response.user_id is None:
        return f"error:{response.message}"
    return f"success:{response.user_id}:{response.message}"


def pause_music(music_user_id: int | None) -> str:
    return "pause_music"


def resume_music(music_user_id: int | None) -> str:
    return "resume_music"


def play_next(music_user_id: int | None) -> str:
    return "play_next"


def play_previous(music_user_id: int | None) -> str:
    return "play_previous"


def set_volume(volume: int, music_user_id: int | None) -> str:
    if volume < 0 or volume > 100:
        return "error:音量必须在0-100之间"
    return f"set_volume:{volume}"


def get_player_status(music_user_id: int | None) -> str:
    return "get_status"
