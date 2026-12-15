"""/api/music 路由（阶段一：除 /chat 与 /greeting 外的全部端点）。

/chat 与 /greeting 属于对话主链路，在阶段二接入 LangGraph 后挂载。
响应均为 ResponseModel(by_alias) 序列化，JSON 键名与原 Java 版一致。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.cache_store import get_cache
from app.db import get_db
from app.schemas import (
    AgentReply,
    CaptchaLoginRequest,
    CaptchaResponse,
    ChatRequest,
    CookieStatusResponse,
    GenreResult,
    LoginRequest,
    LoginResponse,
    MusicSongDto,
    NeteaseCookieResponse,
    NeteaseLoginRequest,
    PlayHistoryResponse,
    PlayHistoryRequest,
    PlayUrlResponse,
    QrImageResponse,
    QrKeyResponse,
    QrStatusResponse,
    RegisterRequest,
    SearchResponse,
)
from app.services import auth, chat as chat_service, genre, history, netease_auth
from app import netease, tools

router = APIRouter(prefix="/api/music")


@router.post("/login", response_model=LoginResponse)
def login(request: LoginRequest, session: Session = Depends(get_db)) -> LoginResponse:
    return auth.login(session, get_cache(), request.account, request.password, request.cookie)


@router.post("/register", response_model=LoginResponse)
def register(request: RegisterRequest, session: Session = Depends(get_db)) -> LoginResponse:
    return auth.register(session, get_cache(), request.account, request.password, request.cookie)


@router.get("/search", response_model=SearchResponse)
def search(
    keywords: str,
    user_id: int = Query(alias="userId"),
    session: Session = Depends(get_db),
) -> SearchResponse:
    songs = tools.search_songs(session, get_cache(), keywords, user_id)
    return SearchResponse(songs=songs)


@router.get("/play-url", response_model=PlayUrlResponse)
def play_url(
    song_id: int = Query(alias="songId"),
    user_id: int = Query(alias="userId"),
    session: Session = Depends(get_db),
) -> PlayUrlResponse:
    url = tools.get_play_url(session, get_cache(), song_id, user_id)
    return PlayUrlResponse(song_id=song_id, url=url)


@router.get("/cache-song-id", response_model=int | None)
def cache_song_id(
    index: int,
    user_id: int = Query(alias="userId"),
    session: Session = Depends(get_db),
) -> int | None:
    """按 1-based 序号返回裸 songId；越界/非法返回 null（与原版一致）。"""
    return tools.get_song_from_cache(session, get_cache(), index, user_id)


@router.get("/lyric/new")
def lyric(id: int) -> dict:
    """歌词透传（不依赖数据库，与原版一致）。"""
    return netease.get_lyric(id)


@router.post("/chat", response_model=AgentReply)
def chat(request: ChatRequest, session: Session = Depends(get_db)) -> AgentReply:
    return chat_service.chat(session, get_cache(), request.message, request.user_id)


@router.get("/greeting", response_model=AgentReply)
def get_greeting(user_id: int = Query(alias="userId"), session: Session = Depends(get_db)) -> AgentReply:
    return chat_service.generate_greeting(session, get_cache(), user_id)


@router.post("/play-history")
def record_play_history(request: PlayHistoryRequest, session: Session = Depends(get_db)) -> dict:
    history.record_play(
        session,
        request.user_id,
        request.song_id,
        request.song_name,
        request.artist,
        request.duration,
        request.completed,
    )
    history.update_preference(session, request.user_id, request.artist)
    return {"success": True, "message": "播放历史已记录"}


@router.get("/play-history", response_model=list[PlayHistoryResponse])
def get_play_history(user_id: int = Query(alias="userId"), session: Session = Depends(get_db)):
    rows = history.get_unique_recent_history(session, user_id)
    return [
        PlayHistoryResponse(
            id=r.id,
            user_id=r.user_id,
            song_id=r.song_id,
            song_name=r.song_name,
            artist=r.artist,
            play_duration=r.play_duration,
            completed=r.completed,
            genre=r.genre,
            genre_source=r.genre_source,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.delete("/play-history")
def clear_play_history(user_id: int = Query(alias="userId"), session: Session = Depends(get_db)) -> dict:
    """清空播放历史（前端"清空记录"按钮，原 Java 版未实现的端点）。"""
    history.clear_history(session, user_id)
    return {"success": True, "message": "播放历史已清空"}


@router.get("/user-preference")
def get_user_preference(user_id: int = Query(alias="userId"), session: Session = Depends(get_db)) -> dict:
    return history.analyze_user_preference(session, user_id)


@router.get("/genre", response_model=GenreResult)
def get_genre(
    artist: str,
    song_id: int = Query(alias="songId"),
    song_name: str = Query(alias="songName"),
    session: Session = Depends(get_db),
) -> GenreResult:
    return genre.get_genre(session, get_cache(), song_id, song_name, artist)


@router.post("/genres/batch", response_model=dict[str, str])
def get_batch_genres(songs: list[MusicSongDto], session: Session = Depends(get_db)) -> dict[str, str]:
    result = genre.batch_load_genres(session, get_cache(), songs)
    return {str(k): v for k, v in result.items()}


# ---------- 网易云授权 ----------

@router.post("/netease-login", response_model=NeteaseCookieResponse)
def netease_login(request: NeteaseLoginRequest) -> NeteaseCookieResponse:
    return netease_auth.login_by_password(request.login_type, request.account, request.password)


@router.get("/cookie-status", response_model=CookieStatusResponse)
def check_cookie_status(cookie: str) -> CookieStatusResponse:
    if not cookie.strip():
        raise HTTPException(status_code=400, detail="cookie 不能为空")
    return CookieStatusResponse(valid=netease_auth.validate_cookie(cookie))


@router.post("/send-captcha", response_model=CaptchaResponse)
def send_captcha(phone: str) -> CaptchaResponse:
    if not phone.strip():
        raise HTTPException(status_code=400, detail="phone 不能为空")
    return netease_auth.send_captcha(phone)


@router.post("/captcha-login", response_model=NeteaseCookieResponse)
def captcha_login(request: CaptchaLoginRequest) -> NeteaseCookieResponse:
    return netease_auth.login_with_captcha(request.phone, request.captcha)


@router.get("/qr-key", response_model=QrKeyResponse)
def generate_qr_key() -> QrKeyResponse:
    return netease_auth.generate_qr_key()


@router.get("/qr-create", response_model=QrImageResponse)
def create_qr_image(key: str) -> QrImageResponse:
    if not key.strip():
        raise HTTPException(status_code=400, detail="key 不能为空")
    return netease_auth.create_qr_image(key)


@router.get("/qr-check", response_model=QrStatusResponse)
def check_qr_status(key: str) -> QrStatusResponse:
    if not key.strip():
        raise HTTPException(status_code=400, detail="key 不能为空")
    return netease_auth.check_qr_status(key)


@router.post("/qr-login", response_model=LoginResponse)
def complete_qr_login(cookie: str, session: Session = Depends(get_db)) -> LoginResponse:
    if not cookie.strip():
        # 与原版一致：400 + LoginResponse JSON（而非 detail 包装）
        return JSONResponse(
            status_code=400,
            content=LoginResponse(user_id=None, message="Cookie 不能为空").model_dump(by_alias=True),
        )
    result = netease_auth.complete_qr_login(session, get_cache(), cookie)
    if result.user_id is None:
        return JSONResponse(status_code=400, content=result.model_dump(by_alias=True))
    return result
