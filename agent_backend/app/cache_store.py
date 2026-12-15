"""Redis 可选缓存层（对应原 RedisTemplate 各 key 用法）。

语义与原版一致：
  music:auth:{userId}              String  网易云 cookie       TTL 30 天
  music:recommend:{userId}         String  推荐歌曲列表 JSON    TTL 30 分钟
  conversation:history:{userId}    List    {role,content,ts}   TTL 1 小时，超 20 条裁剪
  music:pending-switch:{userId}    String  待切换账号           TTL 10 分钟
  music:genre:{songId}             String  风格代码             TTL 30 天

Redis 不配置（REDIS_HOST 为空）或任何操作失败时静默降级（返回 None/False，
由上层回退 MySQL），与原版 @Autowired(required=false) + try/catch 行为一致。
"""
from __future__ import annotations

import json
import logging
from datetime import timedelta

from app.config import get_settings

log = logging.getLogger(__name__)

AUTH_TTL = timedelta(days=30)
RECOMMEND_TTL = timedelta(minutes=30)
CONVERSATION_TTL = timedelta(hours=1)
CONVERSATION_MAX_LEN = 20
PENDING_SWITCH_TTL = timedelta(minutes=10)
GENRE_TTL = timedelta(days=30)


def auth_key(user_id: int) -> str:
    return f"music:auth:{user_id}"


def recommend_key(user_id: int) -> str:
    return f"music:recommend:{user_id}"


def pending_switch_key(user_id: int) -> str:
    return f"music:pending-switch:{user_id}"


def conversation_history_key(user_id: int) -> str:
    return f"conversation:history:{user_id}"


def genre_key(song_id: int) -> str:
    return f"music:genre:{song_id}"


class RedisCache:
    """薄封装：所有方法吞异常，失败时返回安全默认值并 log.warn。"""

    def __init__(self) -> None:
        settings = get_settings()
        self._redis = None
        if settings.redis_enabled:
            try:
                import redis as redis_lib

                self._redis = redis_lib.Redis(
                    host=settings.redis_host,
                    port=settings.redis_port,
                    password=settings.redis_password or None,
                    db=settings.redis_db,
                    decode_responses=True,
                    socket_connect_timeout=3,
                    socket_timeout=3,
                )
                self._redis.ping()
                log.info("Redis 已连接: %s:%s", settings.redis_host, settings.redis_port)
            except Exception as e:  # noqa: BLE001
                log.warning("Redis 连接失败，相关功能降级为仅数据库: %s", e)
                self._redis = None

    @property
    def available(self) -> bool:
        return self._redis is not None

    # ---------- String ----------

    def set_string(self, key: str, value: str, ttl: timedelta) -> bool:
        if self._redis is None:
            return False
        try:
            self._redis.set(key, value, ex=int(ttl.total_seconds()))
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("Redis 写入失败(%s): %s", key, e)
            return False

    def get_string(self, key: str) -> str | None:
        if self._redis is None:
            return None
        try:
            return self._redis.get(key)
        except Exception as e:  # noqa: BLE001
            log.warning("Redis 读取失败(%s)，降级: %s", key, e)
            return None

    def delete(self, key: str) -> bool:
        if self._redis is None:
            return False
        try:
            self._redis.delete(key)
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("Redis 删除失败(%s): %s", key, e)
            return False

    # ---------- List（对话历史） ----------

    def push_conversation(self, key: str, message: dict[str, str]) -> None:
        if self._redis is None:
            return
        try:
            self._redis.rpush(key, json.dumps(message, ensure_ascii=False))
            size = self._redis.llen(key)
            if size > CONVERSATION_MAX_LEN:
                self._redis.ltrim(key, size - CONVERSATION_MAX_LEN, -1)
            self._redis.expire(key, int(CONVERSATION_TTL.total_seconds()))
        except Exception as e:  # noqa: BLE001
            log.warning("对话历史写入 Redis 失败(%s): %s", key, e)

    def get_conversation_tail(self, key: str, limit: int) -> list[dict[str, str]] | None:
        """取尾部 limit 条；空/未命中返回 None（表示走数据库降级）。"""
        if self._redis is None:
            return None
        try:
            raw = self._redis.lrange(key, -limit, -1)
            if not raw:
                return None
            return [json.loads(item) for item in raw]
        except Exception as e:  # noqa: BLE001
            log.warning("对话历史读取 Redis 失败(%s)，降级数据库: %s", key, e)
            return None


_cache: RedisCache | None = None


def get_cache() -> RedisCache:
    global _cache
    if _cache is None:
        _cache = RedisCache()
    return _cache
