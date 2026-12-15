"""FastAPI 入口。

端口默认 8080，与原 Java 版一致，前端无需改动。
阶段一已挂载 /api/music 全部非对话端点；/chat 与 /greeting 在阶段二接入 LangGraph 后挂载。
"""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.routers import knowledge, music, rank, user


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )
    app = FastAPI(title="Melodio Backend (LangGraph)", version="2.0.0")

    # 对应原 CorsConfig：allowedOriginPatterns=* + allowCredentials=true
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=".*",  # 等价于 originPatterns="*"
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    # 对应原 GlobalExceptionHandler：@Valid 失败 -> {message, field} + HTTP 400
    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        errors = exc.errors()
        first = errors[0] if errors else {}
        field = ".".join(str(loc) for loc in first.get("loc", [])[1:]) or None
        return JSONResponse(
            status_code=400,
            content={"message": first.get("msg", "参数校验失败"), "field": field},
        )

    app.include_router(music.router)
    app.include_router(user.router)
    app.include_router(rank.router)
    app.include_router(knowledge.router)

    @app.on_event("startup")
    def init_knowledge_base() -> None:
        """对应原 RagService 的 @PostConstruct：启动时全量加载知识（失败不阻断启动）。"""
        from app.db import get_session_factory
        from app.rag import initialize_knowledge_base

        session = get_session_factory()()
        try:
            initialize_knowledge_base(session)
            session.commit()
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logging.error("知识库启动初始化失败: %s", e)
        finally:
            session.close()

    @app.get("/health")
    def health() -> dict:
        return {
            "status": "ok",
            "ai_base_url": settings.ai_base_url,
            "music_api_base_url": settings.music_api_base_url,
            "redis_enabled": settings.redis_enabled,
        }

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=True,
    )
