"""网易云授权流程（对应原 NeteaseCookieService / CaptchaLoginService / QrLoginService）。

注意与原版一致：密码/验证码登录成功后 cookie 只返回给前端，不落库；
落库发生在前端带着 cookie 调 /qr-login（complete_qr_login）或 /login /register 时。
"""
from __future__ import annotations

import logging
import time

from sqlalchemy.orm import Session

from app import netease
from app.cache_store import RedisCache
from app.models import UserAccount
from app.schemas import (
    CaptchaResponse,
    LoginResponse,
    NeteaseCookieResponse,
    QrImageResponse,
    QrKeyResponse,
    QrStatusResponse,
)
from app.store import save_user_cookie

log = logging.getLogger(__name__)

PHONE_PATTERN = r"^1[3-9]\d{9}$"


# ---------- 账号密码登录（返回 cookie 给前端，不落库） ----------

def login_by_password(login_type: str, account: str, password: str) -> NeteaseCookieResponse:
    if login_type == "phone":
        endpoint, params = "/login/cellphone", {"phone": account, "password": password}
    else:  # email
        endpoint, params = "/login", {"email": account, "password": password}
    response = netease.login_by_password(endpoint, params)
    ok, music_u, error = netease.parse_password_login_response(response)
    return NeteaseCookieResponse.ok(music_u) if ok else NeteaseCookieResponse.fail(error or "登录失败")


# ---------- Cookie 校验 ----------

def validate_cookie(cookie: str | None) -> bool:
    """格式校验（必须含 MUSIC_U）→ 网易云 /login/status 校验；502 网络错误时宽松认为有效。"""
    if not cookie or not cookie.strip():
        return False
    if "MUSIC_U=" not in cookie:
        log.warning("Cookie 格式无效：缺少 MUSIC_U")
        return False

    try:
        response = netease.login_status(cookie)
        if response is None:
            # 请求异常（连接失败等），与原版 502 宽松策略对齐
            log.warning("Cookie 验证请求失败（网关不可达），采用宽松策略：认为 Cookie 仍然有效")
            return True
        code = response.get("code")
        if code == 200:
            return True
        log.warning("Cookie 验证失败：code=%s", code)
        return False
    except Exception as e:  # noqa: BLE001
        log.error("Cookie 验证失败: %s", e)
        return False


# ---------- 验证码登录 ----------

def send_captcha(phone: str | None) -> CaptchaResponse:
    if not phone or not phone.strip():
        return CaptchaResponse.fail("手机号不能为空")
    import re

    if not re.match(PHONE_PATTERN, phone):
        return CaptchaResponse.fail("手机号格式错误")
    response = netease.send_captcha(phone)
    result = netease.parse_captcha_sent_response(response)
    return CaptchaResponse(success=result.success, message=result.message)


def login_with_captcha(phone: str | None, captcha: str | None) -> NeteaseCookieResponse:
    if not phone or not phone.strip():
        return NeteaseCookieResponse.fail("手机号不能为空")
    if not captcha or not captcha.strip():
        return NeteaseCookieResponse.fail("验证码不能为空")
    import re

    if not re.match(PHONE_PATTERN, phone):
        return NeteaseCookieResponse.fail("手机号格式错误")
    response = netease.login_by_captcha(phone, captcha)
    ok, music_u, error = netease.parse_captcha_login_response(response)
    return NeteaseCookieResponse.ok(music_u) if ok else NeteaseCookieResponse.fail(error or "登录失败")


# ---------- 扫码登录 ----------

def generate_qr_key() -> QrKeyResponse:
    response = netease.qr_key()
    if response and response.get("code") == 200:
        unikey = (response.get("data") or {}).get("unikey")
        if unikey:
            return QrKeyResponse.ok(unikey)
    return QrKeyResponse.fail("生成二维码 Key 失败")


def create_qr_image(key: str) -> QrImageResponse:
    response = netease.qr_create(key)
    if response and response.get("code") == 200:
        data = response.get("data") or {}
        qrurl, qrimg = data.get("qrurl"), data.get("qrimg")
        if qrurl:
            return QrImageResponse.ok(qrurl, qrimg or "")
    return QrImageResponse.fail("生成二维码图片失败")


def check_qr_status(key: str) -> QrStatusResponse:
    response = netease.qr_check(key)
    if response is None:
        return QrStatusResponse(code=-1, message="网络错误", cookie=None)
    code = response.get("code")
    message = response.get("message") or ""
    cookie = response.get("cookie")
    if code == 800:
        return QrStatusResponse.expired()
    if code == 801:
        return QrStatusResponse.waiting()
    if code == 802:
        return QrStatusResponse.scanned()
    if code == 803:
        return QrStatusResponse.ok(netease.extract_music_u(cookie) or "")
    return QrStatusResponse(code=code if code is not None else -1, message=message, cookie=None)


def complete_qr_login(session: Session, cache: RedisCache, cookie: str) -> LoginResponse:
    """扫码成功后：/login/status 取用户信息 → 自动注册/更新 user_account → 存 cookie。"""
    try:
        response = netease.login_status(cookie)
        if response is None:
            return LoginResponse(user_id=None, message="获取用户信息失败")
        data = response.get("data") or {}
        account = data.get("account")
        if not account:
            log.error("获取用户信息失败: %s", response)
            return LoginResponse(user_id=None, message="获取用户信息失败")

        user_id = account.get("id")
        nickname = account.get("nickname") or "用户"
        avatar_url = account.get("avatarUrl") or ""

        if not user_id:
            return LoginResponse(user_id=None, message="无效的用户信息")

        existing = session.query(UserAccount).filter(UserAccount.music_user_id == user_id).first()
        if existing is not None:
            user = existing
            user.nickname = nickname
            user.avatar_url = avatar_url
            log.info("更新已存在用户: userId=%s, nickname=%s", user_id, nickname)
        else:
            user = UserAccount(
                music_user_id=user_id,
                account=str(user_id),  # 用 userId 作为账号
                password=f"qr_login_{int(time.time() * 1000)}",  # 随机密码
                nickname=nickname,
                avatar_url=avatar_url,
            )
            log.info("自动注册新用户: userId=%s, nickname=%s", user_id, nickname)
        session.add(user)
        session.flush()

        save_user_cookie(session, cache, user, cookie)

        log.info("二维码登录成功: userId=%s, nickname=%s", user_id, nickname)
        return LoginResponse(user_id=user_id, message=nickname)
    except Exception as e:  # noqa: BLE001
        log.error("完成二维码登录失败: %s", e)
        return LoginResponse(user_id=None, message=f"登录失败: {e}")
