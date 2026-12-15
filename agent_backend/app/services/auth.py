"""账号密码登录/注册（对应原 AuthService；密码保持明文比对以维持行为一致）。

LoginResponse 语义：失败时 user_id=None + 中文错误文案（"用户不存在"/"密码错误"/"用户名已存在"）。
"""
from __future__ import annotations

import logging
import time

from sqlalchemy.orm import Session

from app.cache_store import RedisCache
from app.schemas import LoginResponse
from app.store import find_user_by_account, save_user_cookie

log = logging.getLogger(__name__)


def login(session: Session, cache: RedisCache, account: str, password: str, cookie: str) -> LoginResponse:
    user = find_user_by_account(session, account)
    if user is None:
        return LoginResponse(user_id=None, message="用户不存在")
    if user.password != password:
        return LoginResponse(user_id=None, message="密码错误")

    # 提供了新 cookie 才更新（与原版一致）
    if cookie and cookie.strip():
        save_user_cookie(session, cache, user, cookie)

    return LoginResponse(user_id=user.music_user_id, message=user.nickname or "")


def register(session: Session, cache: RedisCache, account: str, password: str, cookie: str) -> LoginResponse:
    if find_user_by_account(session, account) is not None:
        return LoginResponse(user_id=None, message="用户名已存在")

    from app.models import UserAccount

    music_user_id = int(time.time() * 1000)  # 时间戳伪 ID（与原版一致）
    user = UserAccount(
        account=account,
        password=password,
        music_user_id=music_user_id,
        nickname=account,
    )
    session.add(user)
    session.flush()

    save_user_cookie(session, cache, user, cookie)

    return LoginResponse(user_id=music_user_id, message=user.nickname or "")
