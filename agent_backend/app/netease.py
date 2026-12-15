"""网易云 API 网关客户端（对应原 MusicApiService / NeteaseCookieService /
QrLoginService / CaptchaLoginService 里的所有 RestTemplate 调用）。

所有网易云操作都经 NeteaseCloudMusicApi 网关（默认 http://127.0.0.1:3000），
加密在网关侧完成，本模块只做 HTTP 与 JSON 解析。
网关异常不向上抛：与原版一致，失败返回空值/None/空列表。
"""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

_client: httpx.Client | None = None


def _client_instance() -> httpx.Client:
    global _client
    if _client is None:
        settings = get_settings()
        _client = httpx.Client(
            timeout=settings.music_api_timeout_seconds,
            headers={"User-Agent": "Mozilla/5.0 (Melodio-Backend)"},
        )
    return _client


def _get(path: str) -> dict[str, Any] | None:
    """GET 请求并解析 JSON；失败返回 None（与原版降级行为一致）。"""
    url = get_settings().music_api_base_url + path
    try:
        resp = _client_instance().get(url)
        return resp.json()
    except Exception as e:  # noqa: BLE001 - 网关任何异常都降级
        log.error("网易云网关 GET 失败: %s, 错误: %s", path, e)
        return None


# ---------- 搜索 / 播放链接 / 歌词 ----------

def search_songs_raw(keywords: str) -> list[dict[str, Any]]:
    """GET /search?keywords={}&type=1，返回 result.songs 原始数组（可能为空）。"""
    node = _get(f"/search?keywords={keywords}&type=1")
    songs = node and (node.get("result") or {}).get("songs")
    return songs if isinstance(songs, list) else []


def get_play_url(song_id: int, cookie: str) -> str | None:
    """GET /song/url/v1?id={}&level=lossless&cookie={}。

    注意保留原版怪癖：cookie 以原始 query 参数拼接（不做 URL 编码），
    无 MUSIC_U= 前缀时自动补。
    """
    formatted = cookie if "MUSIC_U=" in cookie else "MUSIC_U=" + cookie
    url = f"{get_settings().music_api_base_url}/song/url/v1?id={song_id}&level=lossless&cookie={formatted}"
    try:
        node = _client_instance().get(url).json()
    except Exception as e:  # noqa: BLE001
        log.error("获取播放链接失败, songId: %s, 错误: %s", song_id, e)
        return None
    data = (node or {}).get("data")
    if isinstance(data, list) and data:
        return data[0].get("url")
    log.warning("未找到播放 URL: songId=%s", song_id)
    return None


def get_lyric(song_id: int) -> dict[str, Any]:
    """GET /lyric/new?id={}，提取 yrc（逐字）+ lrc（普通）两段；失败返回 {}。"""
    node = _get(f"/lyric/new?id={song_id}")
    if not node or node.get("code") != 200:
        log.warning("获取歌词失败: songId=%s", song_id)
        return {}
    result: dict[str, Any] = {}
    yrc = node.get("yrc")
    if yrc:
        result["yrc"] = {"version": yrc.get("version", 0), "lyric": yrc.get("lyric", "")}
    lrc = node.get("lrc")
    if lrc:
        result["lrc"] = {"version": lrc.get("version", 0), "lyric": lrc.get("lyric", "")}
    return result


# ---------- 登录状态 ----------

def login_status(cookie: str) -> dict[str, Any] | None:
    """GET /login/status?cookie={}，返回完整响应 JSON（失败 None）。"""
    return _get(f"/login/status?cookie={cookie}")


# ---------- 账号密码登录（POST form） ----------

def login_by_password(endpoint: str, params: dict[str, str]) -> dict[str, Any] | None:
    """POST /login/cellphone 或 /login（application/x-www-form-urlencoded）。"""
    url = get_settings().music_api_base_url + endpoint
    try:
        resp = _client_instance().post(
            url, data=params, headers={"Content-Type": "application/x-www-form-urlencoded"}
        )
        return resp.json()
    except Exception as e:  # noqa: BLE001
        log.error("密码登录失败: %s %s=%s, 错误: %s", endpoint, next(iter(params), ""), params.get(next(iter(params), "")), e)
        return None


def login_by_captcha(phone: str, captcha: str) -> dict[str, Any] | None:
    """GET /login/cellphone?phone={}&captcha={}（验证码登录走 GET）。"""
    return _get(f"/login/cellphone?phone={phone}&captcha={captcha}")


def send_captcha(phone: str) -> dict[str, Any] | None:
    """GET /captcha/sent?phone={}。"""
    return _get(f"/captcha/sent?phone={phone}")


# ---------- 扫码登录 ----------

def qr_key() -> dict[str, Any] | None:
    return _get("/login/qr/key")


def qr_create(key: str) -> dict[str, Any] | None:
    return _get(f"/login/qr/create?key={key}&qrimg=true")


def qr_check(key: str) -> dict[str, Any] | None:
    # 附 timestamp 防缓存（与原版一致）
    timestamp = int(time.time() * 1000)
    return _get(f"/login/qr/check?key={key}&timestamp={timestamp}")


# ---------- 排行榜 ----------

# 榜单类型 -> 网易云歌单 id（热歌榜/新歌榜/飙升榜）
TOPLIST_IDS = {
    "hot": 3778678,     # 热歌榜
    "new": 3779629,     # 新歌榜
    "rising": 19723756,  # 飙升榜
}


def playlist_detail(playlist_id: int) -> dict[str, Any] | None:
    """GET /playlist/detail?id={}（本网关版本的 /top/list 只支持 id 调用）。"""
    return _get(f"/playlist/detail?id={playlist_id}")


# ---------- 公共解析 ----------

def extract_music_u(cookie_str: str | None) -> str | None:
    """从完整 Cookie 串里提取 MUSIC_U=xxx 片段（返回带前缀的完整片段）。

    格式: MUSIC_U=xxx; Path=/; Domain=.music.163.com
    """
    if not cookie_str:
        return None
    for part in cookie_str.split(";"):
        trimmed = part.strip()
        if trimmed.startswith("MUSIC_U="):
            return trimmed
    return None


def parse_password_login_response(response: dict[str, Any] | None) -> tuple[bool, str | None, str | None]:
    """解析账号密码登录响应，返回 (success, music_u, error_message)。

    错误码映射与原 NeteaseCookieService 一致：
      10004/10003 安全检测；400/501/502 账号或密码错误。
    """
    try:
        code = (response or {}).get("code")
        if code == 200:
            music_u = extract_music_u((response or {}).get("cookie"))
            if music_u:
                return True, music_u, None
            return False, None, "未找到有效的 Cookie"
        message = (response or {}).get("message") or "登录失败"
        if code in (10004, 10003):
            return False, None, f"网易云安全检测：{message}。建议手动获取 Cookie 或稍后重试。"
        if code in (400, 501, 502):
            return False, None, "账号或密码错误，请检查后重试"
        return False, None, str(message)
    except Exception as e:  # noqa: BLE001
        log.error("解析登录响应失败: %s", e)
        return False, None, f"解析响应失败: {e}"


def parse_captcha_login_response(response: dict[str, Any] | None) -> tuple[bool, str | None, str | None]:
    """解析验证码登录响应，错误码映射与原 CaptchaLoginService 一致。"""
    try:
        code = (response or {}).get("code")
        if code == 200:
            music_u = extract_music_u((response or {}).get("cookie"))
            if music_u:
                return True, music_u, None
            return False, None, "未找到有效的 Cookie"
        message = (response or {}).get("message") or "登录失败"
        if code == 503:
            return False, None, "验证码错误"
        if code == 504:
            return False, None, "验证码已过期，请重新获取"
        if code in (400, 501):
            return False, None, "手机号不存在"
        if code == 10004:
            return False, None, "当前登录存在安全风险，请15-30分钟后重试"
        return False, None, str(message)
    except Exception as e:  # noqa: BLE001
        log.error("解析登录响应失败: %s", e)
        return False, None, f"解析响应失败: {e}"


def parse_captcha_sent_response(response: dict[str, Any] | None) -> CaptchaSentResult:
    code = (response or {}).get("code")
    message = (response or {}).get("message")
    if code == 200:
        return CaptchaSentResult(True, message or "发送成功")
    return CaptchaSentResult(False, message or "发送失败")


class CaptchaSentResult:
    def __init__(self, success: bool, message: str) -> None:
        self.success = success
        self.message = message
