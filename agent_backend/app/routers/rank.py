"""/api/rank 路由（新增）：排行榜列表 + 强制刷新。

响应契约（前端 rank 页依赖字段名）：
  GET /list?type=hot|new|rising -> [{songId, songName, artist, playCount}]
  POST /refresh-all -> {success, refreshed, failed}
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.cache_store import get_cache
from app.db import get_db
from app.services import rank

router = APIRouter(prefix="/api/rank")


@router.get("/list", response_model=list[dict[str, Any]])
def get_rank_list(
    rank_type: Literal["hot", "new", "rising"] = Query(alias="type"),
    session: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return rank.get_rank_list(session, get_cache(), rank_type)


@router.post("/refresh-all")
def refresh_all_ranks(session: Session = Depends(get_db)) -> dict[str, Any]:
    return rank.refresh_all(session, get_cache())
