"""Pydantic DTO：字段与原 Java DTO / 实体序列化结果一一对应（JSON 均为 camelCase）。

对照关系：
  LoginRequest/RegisterRequest  -> Java record（@NotBlank 三字段）
  LoginResponse                 -> record LoginResponse(Long userId, String message)
  MusicSongDto                  -> Java class（id/name/artist/genre/genreSource）
  PlayUrlResponse               -> record PlayUrlResponse(Long songId, String url)
  SearchResponse                -> record SearchResponse(List<MusicSongDto> songs)
  NeteaseCookieResponse         -> success/cookie/errorMessage
  CaptchaResponse               -> success/message
  CookieStatusResponse          -> record CookieStatusResponse(boolean valid)
  QrKeyResponse/QrImageResponse/QrStatusResponse -> Java class 字段同名
  GenreResult                   -> genre/source/confidence
  AgentReply                    -> record（阶段二 chat/greeting 使用，先定义好）
  PlayHistoryResponse           -> PlayHistory 实体的 Jackson 序列化（camelCase）
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


def _to_camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.capitalize() for part in rest)


class CamelModel(BaseModel):
    """JSON 键为 camelCase（与 Jackson 序列化一致），内部用 snake_case。"""

    model_config = ConfigDict(alias_generator=_to_camel, populate_by_name=True)


# ---------- 请求 ----------

class LoginRequest(CamelModel):
    account: str = Field(min_length=1)
    password: str = Field(min_length=1)
    cookie: str = Field(min_length=1)


class RegisterRequest(CamelModel):
    account: str = Field(min_length=1)
    password: str = Field(min_length=1)
    cookie: str = Field(min_length=1)


class ChatRequest(CamelModel):
    message: str = Field(min_length=1)
    user_id: int = Field(gt=0)


class NeteaseLoginRequest(CamelModel):
    login_type: Literal["phone", "email"]
    account: str = Field(min_length=1)
    password: str = Field(min_length=1)


class CaptchaLoginRequest(CamelModel):
    phone: str = Field(pattern=r"^1[3-9]\d{9}$")
    captcha: str = Field(pattern=r"^\d{4,6}$")


class PlayHistoryRequest(CamelModel):
    user_id: int = Field(gt=0)
    song_id: int = Field(gt=0)
    song_name: str = Field(min_length=1)
    artist: str = Field(min_length=1)
    album: str | None = None
    duration: int | None = None
    completed: bool | None = None


class MusicSongDto(CamelModel):
    id: int
    name: str
    artist: str
    genre: str | None = None
    genre_source: str | None = None


# ---------- 响应 ----------

class LoginResponse(CamelModel):
    user_id: int | None
    message: str


class SearchResponse(CamelModel):
    songs: list[MusicSongDto]


class PlayUrlResponse(CamelModel):
    song_id: int
    url: str | None


class NeteaseCookieResponse(CamelModel):
    success: bool
    cookie: str | None = None
    error_message: str | None = None

    @classmethod
    def ok(cls, cookie: str) -> "NeteaseCookieResponse":
        return cls(success=True, cookie=cookie)

    @classmethod
    def fail(cls, message: str) -> "NeteaseCookieResponse":
        return cls(success=False, error_message=message)


class CaptchaResponse(CamelModel):
    success: bool
    message: str

    @classmethod
    def ok(cls, message: str) -> "CaptchaResponse":
        return cls(success=True, message=message)

    @classmethod
    def fail(cls, message: str) -> "CaptchaResponse":
        return cls(success=False, message=message)


class CookieStatusResponse(CamelModel):
    valid: bool


class QrKeyResponse(CamelModel):
    success: bool
    unikey: str | None = None
    error_message: str | None = None

    @classmethod
    def ok(cls, unikey: str) -> "QrKeyResponse":
        return cls(success=True, unikey=unikey)

    @classmethod
    def fail(cls, message: str) -> "QrKeyResponse":
        return cls(success=False, error_message=message)


class QrImageResponse(CamelModel):
    success: bool
    qrurl: str | None = None
    qrimg: str | None = None
    error_message: str | None = None

    @classmethod
    def ok(cls, qrurl: str, qrimg: str) -> "QrImageResponse":
        return cls(success=True, qrurl=qrurl, qrimg=qrimg)

    @classmethod
    def fail(cls, message: str) -> "QrImageResponse":
        return cls(success=False, error_message=message)


class QrStatusResponse(CamelModel):
    code: int  # 800 过期 / 801 等待 / 802 已扫 / 803 成功
    message: str
    cookie: str | None = None
    # Java 的 isSuccess() 会被 Jackson 序列化成 "success" 字段，保持一致
    success: bool = False

    @classmethod
    def expired(cls) -> "QrStatusResponse":
        return cls(code=800, message="二维码已过期", success=False)

    @classmethod
    def waiting(cls) -> "QrStatusResponse":
        return cls(code=801, message="等待扫码", success=False)

    @classmethod
    def scanned(cls) -> "QrStatusResponse":
        return cls(code=802, message="已扫码，等待确认", success=False)

    @classmethod
    def ok(cls, cookie: str) -> "QrStatusResponse":
        return cls(code=803, message="登录成功", cookie=cookie, success=True)


class GenreResult(CamelModel):
    genre: str
    source: Literal["CACHE", "DATABASE", "AI", "DEFAULT"]
    confidence: int

    @classmethod
    def from_cache(cls, genre: str) -> "GenreResult":
        return cls(genre=genre, source="CACHE", confidence=100)

    @classmethod
    def from_database(cls, genre: str) -> "GenreResult":
        return cls(genre=genre, source="DATABASE", confidence=95)

    @classmethod
    def from_ai(cls, genre: str) -> "GenreResult":
        return cls(genre=genre, source="AI", confidence=85)

    @classmethod
    def from_default(cls, genre: str) -> "GenreResult":
        return cls(genre=genre, source="DEFAULT", confidence=50)


class AgentReply(CamelModel):
    """对话响应（阶段二使用）。action 为交给前端执行的指令字符串。"""

    reply: str
    songs: list[MusicSongDto] = Field(default_factory=list)
    song_id: int | None = None
    action: str | None = None
    new_user_id: int | None = None
    new_nickname: str | None = None


class PlayHistoryResponse(CamelModel):
    """GET /play-history 响应元素：PlayHistory 实体的 Jackson 序列化形态。"""

    id: int
    user_id: int
    song_id: int
    song_name: str
    artist: str
    play_duration: int | None = None
    completed: bool | None = None
    genre: str | None = None
    genre_source: str | None = None
    created_at: datetime | None = None


class TopArtist(CamelModel):
    artist: str
    play_count: int
    last_played: datetime
