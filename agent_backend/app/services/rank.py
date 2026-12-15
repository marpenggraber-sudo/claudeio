"""排行榜服务（新增业务，对应前端排行榜页的 /api/rank/* 契约）。

设计：
  - 三个榜单类型：hot（热歌榜）/ new（新歌榜）/ rising（飙升榜），映射到网易云歌单 id
  - 数据源：网易云 /playlist/detail（该网关版本 /top/list 只支持 id 调用）
  - 列表项契约（前端 rank 页依赖）：songId / songName / artist / playCount
  - 单曲播放量网易云不直接提供，用榜单总播放量按名次衰减估算（第 1 名 ≈ 总量），
    保证 playCount 随名次单调递减且量级真实
  - 缓存：Redis rank:{type}（TTL 10 分钟）+ MySQL rank_cache 兜底（Redis 降级时读）
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import netease
from app.cache_store import RedisCache
from app.models import RankCache

log = logging.getLogger(__name__)

RANK_CACHE_TTL = timedelta(minutes=10)


def rank_key(rank_type: str) -> str:
    return f"rank:{rank_type}"


def _estimate_play_count(total_play_count: int, index: int) -> int:
    return max(total_play_count // (index + 1), 1)


def _parse_rank_response(data: dict[str, Any] | None) -> list[dict[str, Any]]:
    """playlist.detail 响应 -> [{songId, songName, artist, playCount}]。"""
    if not data or data.get("code") != 200:
        log.warning("拉取榜单失败: code=%s", (data or {}).get("code"))
        return []
    playlist = data.get("playlist") or {}
    tracks = (playlist.get("tracks") or [])[:100]
    total_play_count = int(playlist.get("playCount") or 0)

    items: list[dict[str, Any]] = []
    for i, track in enumerate(tracks):
        artists = track.get("ar") or track.get("artists") or []
        artist = "/".join(a.get("name", "Unknown") for a in artists if isinstance(a, dict))
        items.append(
            {
                "songId": track.get("id"),
                "songName": track.get("name", "Unknown"),
                "artist": artist or "Unknown",
                "playCount": _estimate_play_count(total_play_count, i),
            }
        )
    return items


def fetch_rank(rank_type: str) -> list[dict[str, Any]]:
    """直接从网易云拉取指定榜单（不做缓存）。未知类型返回空列表。"""
    playlist_id = netease.TOPLIST_IDS.get(rank_type)
    if playlist_id is None:
        log.warning("未知榜单类型: %s", rank_type)
        return []
    return _parse_rank_response(netease.playlist_detail(playlist_id))


def get_rank_list(session: Session, cache: RedisCache, rank_type: str) -> list[dict[str, Any]]:
    """读缓存优先：Redis -> MySQL rank_cache -> 现拉并双写。"""
    # L1: Redis
    raw = cache.get_string(rank_key(rank_type))
    if raw:
        return _loads(raw)

    # L2: MySQL 兜底
    row = session.scalar(
        select(RankCache).where(RankCache.rank_type == rank_type).limit(1)
    )
    if row is not None:
        return _loads(row.songs_json)

    # L3: 现拉 + 双写
    items = fetch_rank(rank_type)
    if items:
        save_rank(session, cache, rank_type, items)
    return items


def refresh_all(session: Session, cache: RedisCache) -> dict[str, Any]:
    """强制重新拉取全部榜单并双写缓存。"""
    refreshed: list[str] = []
    failed: list[str] = []
    for rank_type in netease.TOPLIST_IDS:
        items = fetch_rank(rank_type)
        if items:
            save_rank(session, cache, rank_type, items)
            refreshed.append(rank_type)
        else:
            failed.append(rank_type)
    return {"success": not failed, "refreshed": refreshed, "failed": failed}


def save_rank(session: Session, cache: RedisCache, rank_type: str, items: list[dict[str, Any]]) -> None:
    payload = json.dumps(items, ensure_ascii=False)
    cache.set_string(rank_key(rank_type), payload, RANK_CACHE_TTL)

    row = session.scalar(select(RankCache).where(RankCache.rank_type == rank_type).limit(1))
    if row is None:
        row = RankCache(rank_type=rank_type)
    row.songs_json = payload
    row.updated_at = datetime.now()
    session.add(row)


def _loads(raw: str) -> list[dict[str, Any]]:
    try:
        value = json.loads(raw)
        return value if isinstance(value, list) else []
    except Exception as e:  # noqa: BLE001
        log.warning("解析榜单缓存失败: %s", e)
        return []
