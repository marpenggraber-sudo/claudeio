"""全局配置。

键名与原 Java 版 application.yml 保持语义一致：
  - music.ai.api-key / base-url / model  -> AI_API_KEY / AI_BASE_URL / AI_MODEL
  - music.api.base-url                   -> MUSIC_API_BASE_URL（NeteaseCloudMusicApi 网关）
  - rag.similarity.threshold / max.results -> RAG_SIMILARITY_THRESHOLD / RAG_MAX_RESULTS
  - spring.datasource.url                -> DATABASE_URL
  - spring.data.redis.host               -> REDIS_HOST（不配置则 Redis 功能整体降级，走 MySQL）

配置来源优先级：环境变量 > 项目根目录 .env > 代码默认值。
"""
from __future__ import annotations

from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- LLM（OpenAI 兼容协议）----
    # key 直接取系统环境变量 ALIQWEN_API_KEY（也可用 AI_API_KEY 覆盖）
    ai_api_key: str = Field(default="", validation_alias=AliasChoices("AI_API_KEY", "ALIQWEN_API_KEY"))
    ai_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    ai_model: str = "deepseek-v4.1-flash-1017"
    ai_temperature: float = 0.7
    ai_timeout_seconds: float = 30.0

    # ---- NeteaseCloudMusicApi 网关（网易云所有操作都经它，加密在网关侧） ----
    music_api_base_url: str = "http://127.0.0.1:3000"
    music_api_timeout_seconds: float = 10.0

    # ---- MySQL ----
    database_url: str = (
        "mysql+pymysql://root:root@localhost:3306/music_agent"
        "?charset=utf8mb4"
    )

    # ---- Redis（可选：留空 host 则不启用，全部降级 MySQL，与原版行为一致） ----
    redis_host: str = ""
    redis_port: int = 6379
    redis_password: str = ""
    redis_db: int = 0

    # ---- RAG ----
    # 0.6：配合中文向量模型 bge-small-zh 的实测区分度（相关 ~0.65-0.80，无关 <=0.52）
    rag_similarity_threshold: float = 0.6
    rag_max_results: int = 3

    # ---- 服务 ----
    host: str = "0.0.0.0"
    port: int = 8080

    @property
    def redis_enabled(self) -> bool:
        return bool(self.redis_host)


@lru_cache
def get_settings() -> Settings:
    return Settings()
