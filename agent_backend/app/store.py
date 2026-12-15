"""存储门面：Redis 优先 + MySQL 降级的读写组合（对应原 MusicApiService）。

所有函数接收 SQLAlchemy Session，负责组合 cache_store 与 ORM 模型；
事务提交由调用方（FastAPI get_db 或服务层）统一处理。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import cache_store
from app.cache_store import RedisCache
from app.models import AgentConversation, RecommendCacheLog, UserAccount, UserCookie
from app.schemas import MusicSongDto

log = logging.getLogger(__name__)


# ---------- 用户查找 ----------

def find_user_by_music_user_id(session: Session, music_user_id: int) -> UserAccount | None:
    return session.scalar(
        select(UserAccount).where(UserAccount.music_user_id == music_user_id)
    )


def find_user_by_account(session: Session, account: str) -> UserAccount | None:
    return session.scalar(select(UserAccount).where(UserAccount.account == account))


# ---------- Cookie（music:auth:{userId}，TTL 30 天；降级 user_cookie 表最新一条） ----------

def get_auth_cookie(session: Session, cache: RedisCache, music_user_id: int) -> str | None:
    """对应 MusicApiService.getAuthCookie：先 Redis 后 DB。"""
    cached = cache.get_string(cache_store.auth_key(music_user_id))
    if cached:
        return cached
    user = find_user_by_music_user_id(session, music_user_id)
    if user is None:
        return None
    row = session.scalar(
        select(UserCookie)
        .where(UserCookie.user_id == user.id)
        .order_by(UserCookie.updated_at.desc())
        .limit(1)
    )
    return row.cookie_ciphertext if row else None


def save_user_cookie(
    session: Session, cache: RedisCache, user: UserAccount, cookie: str
) -> None:
    """更新（最新一条）或新建 user_cookie，并写 Redis。对应 AuthService/QrLoginService 的存 cookie 逻辑。"""
    row = session.scalar(
        select(UserCookie)
        .where(UserCookie.user_id == user.id)
        .order_by(UserCookie.updated_at.desc())
        .limit(1)
    )
    if row is None:
        row = UserCookie(user_id=user.id)
    row.cookie_ciphertext = cookie
    row.expires_at = datetime.now() + timedelta(days=30)
    session.add(row)
    session.flush()

    cache.set_string(cache_store.auth_key(user.music_user_id), cookie, cache_store.AUTH_TTL)


# ---------- 推荐缓存（music:recommend:{userId} TTL 30 分钟 + recommend_cache_log 双写） ----------

def cache_recommend(
    session: Session, cache: RedisCache, music_user_id: int, songs: list[MusicSongDto]
) -> None:
    cache.set_string(
        cache_store.recommend_key(music_user_id),
        _dumps_songs(songs),
        cache_store.RECOMMEND_TTL,
    )
    user = find_user_by_music_user_id(session, music_user_id)
    if user is not None:
        session.add(
            RecommendCacheLog(
                user_id=user.id,
                query_text="recommend",
                songs_json=_dumps_songs(songs),
            )
        )


def get_cached_recommend(
    session: Session, cache: RedisCache, music_user_id: int
) -> list[MusicSongDto]:
    """Redis 未命中时读 recommend_cache_log 最新一条。"""
    raw = cache.get_string(cache_store.recommend_key(music_user_id))
    if raw:
        try:
            return [MusicSongDto.model_validate(item) for item in _loads_json(raw)]
        except Exception as e:  # noqa: BLE001
            log.warning("解析 Redis 推荐缓存失败: %s", e)

    user = find_user_by_music_user_id(session, music_user_id)
    if user is None:
        return []
    row = session.scalar(
        select(RecommendCacheLog)
        .where(RecommendCacheLog.user_id == user.id)
        .order_by(RecommendCacheLog.created_at.desc())
        .limit(1)
    )
    if row is None:
        return []
    try:
        return [MusicSongDto.model_validate(item) for item in _loads_json(row.songs_json)]
    except Exception as e:  # noqa: BLE001
        log.warning("解析推荐缓存日志失败: %s", e)
        return []


# ---------- 对话历史（conversation:history:{userId} List TTL 1 小时 + agent_conversation 表） ----------

def save_conversation(
    session: Session, cache: RedisCache, music_user_id: int, role: str, content: str
) -> None:
    """user+assistant 消息各存一条 MySQL；同时写 Redis List（超 20 裁剪，TTL 1 小时）。"""
    user = find_user_by_music_user_id(session, music_user_id)
    if user is None:
        return
    session.add(AgentConversation(user_id=user.id, role=role, content=content))
    cache.push_conversation(
        cache_store.conversation_history_key(music_user_id),
        {"role": role, "content": content, "timestamp": datetime.now().isoformat()},
    )


def get_cached_conversation_history(
    session: Session, cache: RedisCache, music_user_id: int, limit: int = 10
) -> list[dict[str, str]]:
    """先取 Redis 尾部 limit 条；未命中降级 MySQL 最近 20 条（与原版一致，不反转）。"""
    cached = cache.get_conversation_tail(cache_store.conversation_history_key(music_user_id), limit)
    if cached:
        return cached
    user = find_user_by_music_user_id(session, music_user_id)
    if user is None:
        return []
    rows = session.scalars(
        select(AgentConversation)
        .where(AgentConversation.user_id == user.id)
        .order_by(AgentConversation.created_at.desc())
        .limit(20)
    ).all()
    return [
        {
            "role": r.role,
            "content": r.content,
            "timestamp": r.created_at.isoformat() if r.created_at else "",
        }
        for r in rows
    ]


def clear_conversation_cache(cache: RedisCache, music_user_id: int) -> None:
    cache.delete(cache_store.conversation_history_key(music_user_id))


# ---------- 待切换账号记忆（仅 Redis，无 DB 降级，TTL 10 分钟） ----------

def cache_pending_switch_account(cache: RedisCache, music_user_id: int, account: str) -> None:
    cache.set_string(cache_store.pending_switch_key(music_user_id), account, cache_store.PENDING_SWITCH_TTL)


def get_pending_switch_account(cache: RedisCache, music_user_id: int) -> str | None:
    return cache.get_string(cache_store.pending_switch_key(music_user_id))


def clear_pending_switch_account(cache: RedisCache, music_user_id: int) -> None:
    cache.delete(cache_store.pending_switch_key(music_user_id))


# ---------- 内部工具 ----------

def _dumps_songs(songs: list[MusicSongDto]) -> str:
    try:
        return _dumps([s.model_dump(by_alias=True, exclude_none=True) for s in songs])
    except Exception:  # noqa: BLE001
        return "[]"


def _dumps(obj: object) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False)


def _loads_json(raw: str) -> list[dict]:
    import json

    return json.loads(raw)
