"""/api/user 路由（新增，对齐前端 utils/api.js 的契约）。

账号/网易云授权端点与 /api/music 下的同名端点共用同一批服务函数
（前端登录页走 /api/user/*，其余音乐功能走 /api/music/*）。
额外新增 update-nickname（修改昵称）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.cache_store import get_cache
from app.db import get_db
from app.schemas import (
    CaptchaLoginRequest,
    CaptchaResponse,
    CookieStatusResponse,
    LoginRequest,
    LoginResponse,
    NeteaseCookieResponse,
    NeteaseLoginRequest,
    QrImageResponse,
    QrKeyResponse,
    QrStatusResponse,
    RegisterRequest,
)
from app.services import auth, netease_auth
from app.store import find_user_by_music_user_id

router = APIRouter(prefix="/api/user")


def _to_camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.capitalize() for part in rest)


class UpdateNicknameRequest(BaseModel):
    model_config = ConfigDict(alias_generator=_to_camel, populate_by_name=True)

    user_id: int = Field(gt=0)
    nickname: str = Field(min_length=1, max_length=128)


@router.post("/login", response_model=LoginResponse)
def login(request: LoginRequest, session: Session = Depends(get_db)) -> LoginResponse:
    return auth.login(session, get_cache(), request.account, request.password, request.cookie)


@router.post("/register", response_model=LoginResponse)
def register(request: RegisterRequest, session: Session = Depends(get_db)) -> LoginResponse:
    return auth.register(session, get_cache(), request.account, request.password, request.cookie)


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
        return JSONResponse(
            status_code=400,
            content=LoginResponse(user_id=None, message="Cookie 不能为空").model_dump(by_alias=True),
        )
    result = netease_auth.complete_qr_login(session, get_cache(), cookie)
    if result.user_id is None:
        return JSONResponse(status_code=400, content=result.model_dump(by_alias=True))
    return result


@router.post("/update-nickname")
def update_nickname(request: UpdateNicknameRequest, session: Session = Depends(get_db)) -> dict:
    user = find_user_by_music_user_id(session, request.user_id)
    if user is None:
        raise HTTPException(status_code=400, detail="用户不存在")
    user.nickname = request.nickname
    session.add(user)
    return {"success": True, "message": "昵称已更新", "nickname": request.nickname}
