"""/api/music/knowledge 路由（对应原 KnowledgeController 的 4 个端点）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.rag import (
    KnowledgeDocument,
    add_knowledge,
    create_default_knowledge,
    rebuild_index,
    retrieve_relevant_knowledge,
)

router = APIRouter(prefix="/api/music/knowledge")


class KnowledgeAddRequest(BaseModel):
    """原版是 Map<String,String>，字段均可空。"""

    title: str | None = None
    content: str | None = None
    type: str | None = None
    keywords: str | None = None


class MusicKnowledgeResponse(BaseModel):
    """MusicKnowledge 实体的 Jackson 序列化形态（camelCase）。"""

    id: int
    title: str
    content: str
    knowledgeType: str | None = None
    relatedKeywords: str | None = None
    createdAt: str | None = None
    updatedAt: str | None = None


@router.post("/add", response_model=MusicKnowledgeResponse)
def add_knowledge_endpoint(request: KnowledgeAddRequest, session: Session = Depends(get_db)):
    knowledge = add_knowledge(session, request.title, request.content, request.type, request.keywords)
    return MusicKnowledgeResponse(
        id=knowledge.id,
        title=knowledge.title,
        content=knowledge.content,
        knowledgeType=knowledge.knowledge_type,
        relatedKeywords=knowledge.related_keywords,
        createdAt=knowledge.created_at.isoformat() if knowledge.created_at else None,
        updatedAt=knowledge.updated_at.isoformat() if knowledge.updated_at else None,
    )


@router.get("/search", response_model=list[dict])
def search_knowledge(
    query: str,
    limit: int = Query(default=5),
    session: Session = Depends(get_db),
) -> list[dict]:
    results = retrieve_relevant_knowledge(session, query, limit)
    return [doc.to_dict() for doc in results]


@router.post("/rebuild-index")
def rebuild_index_endpoint(session: Session = Depends(get_db)):
    rebuild_index(session)
    return "知识库索引重建完成"


@router.post("/init-default")
def init_default_knowledge_endpoint(session: Session = Depends(get_db)):
    create_default_knowledge(session)
    session.commit()
    return "默认知识库创建完成"
