"""播放历史与用户偏好（对应原 PlayHistoryService / UserPreferenceService）。

注意 ID 语义（与原版一致）：
  play_history.user_id / user_preference.user_id 存的是 music_user_id（网易云侧 ID），
  不是 user_account 自增主键。
"""
from __future__ import annotations

import logging
from collections import Counter, OrderedDict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PlayHistory, UserPreference
from app.schemas import TopArtist

log = logging.getLogger(__name__)


# ---------- 播放历史 ----------

def record_play(
    session: Session,
    music_user_id: int,
    song_id: int,
    song_name: str,
    artist: str,
    duration: int | None,
    completed: bool | None,
) -> None:
    session.add(
        PlayHistory(
            user_id=music_user_id,
            song_id=song_id,
            song_name=song_name,
            artist=artist,
            play_duration=duration if duration is not None else 0,
            completed=completed if completed is not None else False,
        )
    )
    log.info(
        "记录播放历史: userId=%s, songId=%s, songName=%s, artist=%s",
        music_user_id, song_id, song_name, artist,
    )


def find_recent_history(session: Session, music_user_id: int, days: int) -> list[PlayHistory]:
    since = datetime.now() - timedelta(days=days)
    # created_at 是秒级 TIMESTAMP，同秒内加 id 降序保证"最新在前"稳定
    return list(
        session.scalars(
            select(PlayHistory)
            .where(PlayHistory.user_id == music_user_id, PlayHistory.created_at >= since)
            .order_by(PlayHistory.created_at.desc(), PlayHistory.id.desc())
        ).all()
    )


def find_completed_history(session: Session, music_user_id: int) -> list[PlayHistory]:
    return list(
        session.scalars(
            select(PlayHistory)
            .where(PlayHistory.user_id == music_user_id, PlayHistory.completed == True)  # noqa: E712
            .order_by(PlayHistory.created_at.desc(), PlayHistory.id.desc())
        ).all()
    )


def has_recommendation_history(session: Session, music_user_id: int) -> bool:
    if find_completed_history(session, music_user_id):
        return True
    return bool(find_recent_history(session, music_user_id, 30))


def get_recent_song_ids(session: Session, music_user_id: int, limit: int) -> list[int]:
    """只取完整播放的歌做推荐去重（避免过滤掉用户跳过的歌）。

    与原版一致：先取最近 limit 条，再去重（结果可能少于 limit）。
    """
    completed = find_completed_history(session, music_user_id)[:limit]
    seen: list[int] = []
    for item in completed:
        if item.song_id not in seen:
            seen.append(item.song_id)
    return seen


def clear_history(session: Session, music_user_id: int) -> None:
    """清空用户的播放历史（前端"清空记录"功能；不清理偏好统计）。"""
    session.query(PlayHistory).filter(PlayHistory.user_id == music_user_id).delete()
    log.info("清空播放历史: userId=%s", music_user_id)


def get_unique_recent_history(session: Session, music_user_id: int) -> list[PlayHistory]:
    """按歌曲去重、保留最新、最多 50 条（前端历史列表）。"""
    rows = session.scalars(
        select(PlayHistory)
        .where(PlayHistory.user_id == music_user_id)
        .order_by(PlayHistory.created_at.desc(), PlayHistory.id.desc())
    ).all()
    seen: set[int] = set()
    result: list[PlayHistory] = []
    for item in rows:
        if item.song_id in seen:
            continue
        seen.add(item.song_id)
        result.append(item)
        if len(result) >= 50:
            break
    return result


# ---------- 用户偏好 ----------

def update_preference(session: Session, music_user_id: int, artist: str) -> None:
    existing = session.scalar(
        select(UserPreference).where(
            UserPreference.user_id == music_user_id, UserPreference.artist == artist
        )
    )
    if existing is not None:
        existing.play_count += 1
        existing.last_played_at = datetime.now()
    else:
        session.add(
            UserPreference(
                user_id=music_user_id,
                artist=artist,
                play_count=1,
                last_played_at=datetime.now(),
            )
        )


def find_top_artists(session: Session, music_user_id: int, limit: int | None = None) -> list[UserPreference]:
    stmt = select(UserPreference).where(UserPreference.user_id == music_user_id)
    if limit is None:
        # findTopArtistsByUserId：仅按 playCount DESC
        stmt = stmt.order_by(UserPreference.play_count.desc())
    else:
        # OrderByPlayCountAndRecency：playCount DESC, lastPlayedAt DESC
        stmt = stmt.order_by(UserPreference.play_count.desc(), UserPreference.last_played_at.desc()).limit(limit)
    return list(session.scalars(stmt).all())


def get_recommendation_keywords(session: Session, music_user_id: int) -> list[str]:
    """近 7 天完整播放的 top3 歌手 + 偏好表补足（去重，最多 3 个）。"""
    keywords: OrderedDict[str, None] = OrderedDict()

    completed = [
        p for p in find_recent_history(session, music_user_id, 7) if p.completed
    ][:20]
    if completed:
        freq = Counter(p.artist for p in completed)
        for artist, _count in sorted(freq.items(), key=lambda kv: kv[1], reverse=True)[:3]:
            keywords[artist] = None

    if len(keywords) < 3:
        for pref in find_top_artists(session, music_user_id, limit=3):
            keywords[pref.artist] = None

    return list(keywords)[:3]


def analyze_user_preference(session: Session, music_user_id: int) -> dict:
    """对应 UserPreferenceService.analyzeUserPreference。"""
    preferences = find_top_artists(session, music_user_id)
    recent_history = find_recent_history(session, music_user_id, 30)
    return {
        "totalArtists": len(preferences),
        "topArtists": [
            TopArtist(
                artist=p.artist,
                play_count=p.play_count,
                last_played=p.last_played_at,
            ).model_dump(by_alias=True)
            for p in preferences[:5]
        ],
        "recentPlaysCount": len(recent_history),
        "completedPlaysCount": sum(1 for p in recent_history if p.completed),
    }
