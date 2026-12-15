"""歌曲风格识别（对应原 GenreService，三级缓存：Redis → 数据库 → AI 推断）。

阶段一先实现 L1/L2 与降级规则；L3 的 AI 推断在阶段二接入 LLM 后启用
（当前 infer_genre_by_ai 返回 None，直接走 guess_genre_by_artist 降级，
行为上等价于原版 AI 超时/失败时的表现）。
"""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import llm
from app.cache_store import RedisCache, genre_key
from app.models import PlayHistory
from app.schemas import GenreResult

log = logging.getLogger(__name__)

# 全局单线程执行器：AI 推断超时保护用（对应原版 CompletableFuture.supplyAsync）
_AI_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="genre-ai")

VALID_GENRES = [
    "pop", "rock", "electronic", "classical", "folk", "hiphop",
    "jazz", "rnb", "blues", "metal", "ambient", "country",
]

# AI 返回中文风格名时的映射（原 normalizeGenre）
CN_GENRE_MAP = {
    "流行": "pop",
    "摇滚": "rock",
    "电子": "electronic",
    "古典": "classical",
    "民谣": "folk",
    "说唱": "hiphop",
    "嘻哈": "hiphop",
    "爵士": "jazz",
    "rb": "rnb",
    "蓝调": "blues",
    "金属": "metal",
    "轻音乐": "ambient",
    "氛围": "ambient",
    "乡村": "country",
}

GENRE_PROMPT = (
    "请判断歌曲《{song_name}》- {artist} 的音乐风格。\n\n"
    "从以下风格中选择最匹配的一个：\n"
    "pop(流行), rock(摇滚), electronic(电子), classical(古典), "
    "folk(民谣), hiphop(说唱), jazz(爵士), rnb(R&B), "
    "blues(蓝调), metal(金属), ambient(轻音乐), country(乡村)\n\n"
    "只返回英文风格代码，不要解释。"
)


def get_genre(session: Session, cache: RedisCache, song_id: int, song_name: str, artist: str) -> GenreResult:
    # L1: Redis
    cached = cache.get_string(genre_key(song_id))
    if cached:
        return GenreResult.from_cache(cached)

    # L2: 数据库（该歌最近的带风格播放记录）
    row = session.scalar(
        select(PlayHistory)
        .where(PlayHistory.song_id == song_id, PlayHistory.genre.is_not(None))
        .order_by(PlayHistory.created_at.desc(), PlayHistory.id.desc())
        .limit(1)
    )
    if row is not None and row.genre:
        _cache_to_redis(cache, song_id, row.genre)
        return GenreResult.from_database(row.genre)

    # L3: AI 推断（阶段二接入；当前直接降级为歌手名猜测）
    genre = infer_genre_by_ai(song_name, artist)
    if genre is None:
        genre = guess_genre_by_artist(artist)
        _cache_to_redis(cache, song_id, genre)
        return GenreResult.from_default(genre)

    _cache_to_redis(cache, song_id, genre)
    log.info("AI 推断风格成功: songId=%s, songName=%s, artist=%s, genre=%s", song_id, song_name, artist, genre)
    return GenreResult.from_ai(genre)


def infer_genre_by_ai(song_name: str, artist: str) -> str | None:
    """AI 推断风格（对应原版 2 秒超时保护）。

    返回 None 表示超时/不可用（上层降级为歌手名猜测）；
    LLM 调用失败时返回 "default"（与原版 inferGenreByAI 的 catch 行为一致，source=AI）。
    """
    prompt = GENRE_PROMPT.format(song_name=song_name, artist=artist)
    future = _AI_EXECUTOR.submit(llm.generate, prompt)
    try:
        response = future.result(timeout=2)
    except FuturesTimeoutError:
        return None
    except Exception as e:  # noqa: BLE001
        log.error("调用 AI 模型失败: %s", e)
        return "default"
    if not response.strip():
        # 网络失败（llm.generate 吞异常返回空串），视为推断失败走降级
        return None
    return normalize_genre(response.strip().lower())


def normalize_genre(genre: str) -> str:
    """移除标点空格、中文映射、校验合法值；非法一律 default。"""
    cleaned = re.sub(r"[\s\W]+", "", genre, flags=re.UNICODE)
    normalized = CN_GENRE_MAP.get(cleaned, cleaned)
    return normalized if normalized in VALID_GENRES else "default"


def guess_genre_by_artist(artist: str | None) -> str:
    """按歌手名关键词猜测风格（原版降级策略，逐组判断）。"""
    if not artist:
        return "default"
    lower = artist.lower()

    if any(k in lower for k in ("dj", "电音", "alan walker", "marshmello", "avicii")):
        return "electronic"
    if any(k in lower for k in ("beyond", "五月天", "linkin park", "bon jovi", "guns n' roses")):
        return "rock"
    if any(k in lower for k in ("rapper", "mc", "eminem", "drake", "gai", "vava")):
        return "hiphop"
    if any(k in lower for k in ("beethoven", "mozart", "chopin", "贝多芬", "莫扎特", "肖邦")):
        return "classical"
    if "jazz" in lower or "爵士" in artist:
        return "jazz"
    if any(k in lower for k in ("赵雷", "宋冬野", "陈粒", "李志", "folk")):
        return "folk"
    if any(k in lower for k in ("周杰伦", "jay", "邓紫棋", "taylor swift", "ed sheeran")):
        return "pop"
    return "default"


def batch_load_genres(
    session: Session, cache: RedisCache, songs: list
) -> dict[int, str]:
    """批量取风格。原版用 parallelStream 并发；Python 侧暂用顺序循环（阶段三可换线程池）。"""
    return {s.id: get_genre(session, cache, s.id, s.name, s.artist).genre for s in songs}


def _cache_to_redis(cache: RedisCache, song_id: int, genre: str) -> None:
    cache.set_string(genre_key(song_id), genre, timedelta(days=30))
