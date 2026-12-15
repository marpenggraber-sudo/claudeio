"""RAG 音乐知识库（对应原 RagService）。

实现要点（与原版对齐 + 一处修复）：
  - 向量化：本地 ONNX 模型（fastembed，无远程 API 调用）。原版用英文模型
    all-MiniLM-L6-v2，对中文知识库相似度普遍 <0.7、检索几乎永不命中（原版缺陷）；
    这里换用中文优化的 BAAI/bge-small-zh-v1.5（同样本地 ONNX），并配合
    rag.similarity-threshold=0.6，中文查询可正常命中且无噪声
  - 向量存储：进程内存（原版 InMemoryEmbeddingStore），MySQL 只存文本；
    启动/首次使用时全量加载并索引，表空时自动创建 9 条默认知识
  - 检索：内存余弦相似度 + 相似度阈值过滤
  - segment 文本 = title + "\\n" + content，无分块
  - 修复原版已知 bug：rebuild-index 原版因 InMemoryEmbeddingStore 无 clear 而
    重复追加索引，这里改为清空后重建（检索结果不再出现重复条目）
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import MusicKnowledge

log = logging.getLogger(__name__)

EMBEDDING_MODEL_NAME = "BAAI/bge-small-zh-v1.5"

_embedding_model = None
# 内存向量索引：[{doc_id, title, type, text, vector(384,)}]
_index: list[dict] = []
# 是否已完成全量加载（与索引是否为空分开判断，避免 add 先于全量加载导致漏加载）
_initialized = False
_lock = threading.Lock()


class KnowledgeDocument:
    """对应原 dto KnowledgeDocument（Jackson 序列化键为 camelCase）。"""

    def __init__(self, id: int, title: str, content: str, knowledge_type: str, relevance_score: float) -> None:
        self.id = id
        self.title = title
        self.content = content
        self.knowledgeType = knowledge_type
        self.relevanceScore = relevance_score

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "content": self.content,
            "knowledgeType": self.knowledgeType,
            "relevanceScore": self.relevanceScore,
        }


# ---------- 向量模型 ----------

def _get_embedding_model():
    global _embedding_model
    if _embedding_model is None:
        from fastembed import TextEmbedding

        _embedding_model = TextEmbedding(model_name=EMBEDDING_MODEL_NAME)
        log.info("[RAG] 向量模型加载完成: %s", EMBEDDING_MODEL_NAME)
    return _embedding_model


def _embed(text: str) -> np.ndarray:
    model = _get_embedding_model()
    vector = next(iter(model.embed([text])))
    return np.asarray(vector, dtype=np.float32)


def _embed_query(text: str) -> np.ndarray:
    """查询侧向量化：bge 系列模型对 query 有专门的处理（query_embed）。"""
    model = _get_embedding_model()
    try:
        vector = next(iter(model.query_embed([text])))
    except Exception:  # noqa: BLE001 - 模型不支持 query_embed 时退回普通 embed
        vector = next(iter(model.embed([text])))
    return np.asarray(vector, dtype=np.float32)


# ---------- 索引管理 ----------

def _index_knowledge(knowledge: MusicKnowledge) -> None:
    """单条知识向量化入内存索引（对应原 indexKnowledge；title+content 整段，无分块）。"""
    try:
        text = (knowledge.title or "") + "\n" + (knowledge.content or "")
        vector = _embed(text)
        with _lock:
            _index.append(
                {
                    "doc_id": knowledge.id,
                    "title": knowledge.title,
                    "type": knowledge.knowledge_type or "",
                    "text": text,
                    "vector": vector,
                }
            )
        log.debug("[RAG] 已索引知识: id=%s, title=%s", knowledge.id, knowledge.title)
    except Exception as e:  # noqa: BLE001
        log.error("[RAG] 索引知识失败: id=%s, %s", knowledge.id, e)


def initialize_knowledge_base(session: Session) -> int:
    """启动/首次使用时全量加载（对应原 @PostConstruct initializeKnowledgeBase）。

    表空时自动创建 9 条默认知识；失败不抛出（不阻断服务启动）。
    返回加载条数（失败返回 -1）。
    """
    global _initialized
    try:
        with _lock:
            _index.clear()
        rows = list(session.scalars(select(MusicKnowledge)).all())
        if not rows:
            log.info("[RAG] 知识库为空，将创建默认知识")
            create_default_knowledge(session)
            session.commit()
            rows = list(session.scalars(select(MusicKnowledge)).all())
        for row in rows:
            _index_knowledge(row)
        with _lock:
            _initialized = True
        log.info("[RAG] 知识库初始化完成，共加载 %d 条知识", len(rows))
        return len(rows)
    except Exception as e:  # noqa: BLE001
        log.error("[RAG] 知识库初始化失败: %s", e)
        return -1


def ensure_initialized(session: Session) -> None:
    """惰性初始化：未完成全量加载时构建（检索/add 前调用）。"""
    if _initialized:
        return
    initialize_knowledge_base(session)


def rebuild_index(session: Session) -> int:
    """清空后全量重建（修复原版重复追加 bug）。"""
    global _initialized
    log.info("[RAG] 开始重建知识库索引...")
    with _lock:
        _index.clear()
    rows = list(session.scalars(select(MusicKnowledge)).all())
    for row in rows:
        _index_knowledge(row)
    _initialized = True
    log.info("[RAG] 知识库索引重建完成，共 %d 条", len(rows))
    return len(rows)


# ---------- 检索 ----------

def retrieve_relevant_knowledge(
    session: Session, query: str, max_results: int | None = None
) -> list[KnowledgeDocument]:
    """余弦相似度检索 + 阈值过滤；失败返回空列表（不阻断对话）。"""
    settings = get_settings()
    limit = max_results or settings.rag_max_results
    threshold = settings.rag_similarity_threshold
    try:
        ensure_initialized(session)
        with _lock:
            entries = list(_index)
        if not entries:
            return []

        query_vec = _embed_query(query)
        matrix = np.stack([e["vector"] for e in entries])
        # 向量已归一化，点积即余弦相似度
        scores = matrix @ query_vec

        order = np.argsort(scores)[::-1]
        results: list[KnowledgeDocument] = []
        for idx in order[: max(limit * 3, limit)]:
            score = float(scores[idx])
            if score < threshold:
                break
            entry = entries[int(idx)]
            results.append(
                KnowledgeDocument(
                    id=entry["doc_id"],
                    title=entry["title"],
                    content=entry["text"],
                    knowledge_type=entry["type"],
                    relevance_score=round(score, 4),
                )
            )
            if len(results) >= limit:
                break

        log.info(
            "[RAG] 检索完成: query=%s, foundCount=%s, scores=%s",
            query,
            len(results),
            [f"{d.relevanceScore:.2f}" for d in results],
        )
        return results
    except Exception as e:  # noqa: BLE001
        log.error("[RAG] 检索知识失败: query=%s, %s", query, e)
        return []


def format_knowledge_context(documents: list[KnowledgeDocument]) -> str:
    """与原 RagService.formatKnowledgeContext 逐字符一致。"""
    if not documents:
        return ""
    context = "\n\n【相关音乐知识】\n"
    for i, doc in enumerate(documents):
        context += f"{i + 1}. {doc.title}\n{doc.content}\n\n"
    return context


# ---------- 知识 CRUD ----------

def add_knowledge(
    session: Session,
    title: str | None,
    content: str | None,
    knowledge_type: str | None,
    keywords: str | None,
) -> MusicKnowledge:
    """新增知识并立即向量化入索引（对应原 addKnowledge）。"""
    now = datetime.now()
    knowledge = MusicKnowledge(
        title=title or "",
        content=content or "",
        knowledge_type=knowledge_type,
        related_keywords=keywords,
        created_at=now,
        updated_at=now,
    )
    session.add(knowledge)
    session.flush()
    _index_knowledge(knowledge)
    log.info("[RAG] 已添加新知识: id=%s, title=%s", knowledge.id, title)
    return knowledge


def create_default_knowledge(session: Session) -> None:
    """创建 9 条默认知识（与原 createDefaultKnowledge 逐字一致）。

    修复原版缺陷：原版无条件追加，重复调用会产生重复条目；
    这里按标题去重，已存在的默认知识跳过。
    """
    log.info("[RAG] 创建默认音乐知识库...")
    defaults = [
        # 艺术家知识
        ("周杰伦",
         "周杰伦是华语流行音乐天王，以其独特的R&B和中国风融合风格闻名。代表作包括《晴天》《稻香》《青花瓷》等。他的音乐风格多样，涵盖流行、摇滚、嘻哈、中国风等多种元素。",
         "artist", "周杰伦,Jay Chou,华语,流行,R&B,中国风"),
        ("Taylor Swift",
         "Taylor Swift是美国著名流行歌手和词曲作者，以其叙事性歌词和多样化的音乐风格著称。从乡村音乐起步，逐渐转向流行音乐。代表作包括《Love Story》《Shake It Off》《Anti-Hero》等。",
         "artist", "Taylor Swift,泰勒斯威夫特,欧美,流行,乡村"),
        ("陈奕迅",
         "陈奕迅是香港著名歌手，被誉为华语乐坛最具实力的男歌手之一。他的歌声富有情感，演唱风格细腻。代表作包括《十年》《浮夸》《富士山下》《好久不见》等。",
         "artist", "陈奕迅,Eason Chan,粤语,华语,流行"),
        # 音乐风格知识
        ("中国风音乐",
         "中国风音乐是将中国传统音乐元素与现代流行音乐相结合的音乐风格。常使用古筝、琵琶、二胡等传统乐器，歌词多采用古诗词意境。代表歌手有周杰伦、许嵩等。",
         "genre", "中国风,古风,传统,流行"),
        ("R&B音乐",
         "R&B（Rhythm and Blues）节奏布鲁斯，是一种融合了爵士、福音和布鲁斯的音乐风格。特点是强烈的节奏感和情感丰富的演唱。在华语乐坛，周杰伦、陶喆等歌手擅长这种风格。",
         "genre", "R&B,节奏布鲁斯,流行,爵士"),
        ("治愈系音乐",
         "治愈系音乐通常旋律温暖、歌词积极向上，能够给人带来心灵慰藉。常见于轻音乐、民谣、轻快的流行歌曲。适合在心情低落或需要放松时聆听。",
         "genre", "治愈,轻音乐,民谣,放松"),
        ("伤感音乐",
         "伤感音乐通常旋律忧郁、歌词感人，表达失恋、思念、遗憾等情感。适合在心情不好或需要情感宣泄时聆听。代表歌曲如《十年》《后来》《遗憾》等。",
         "genre", "伤感,忧郁,失恋,情歌"),
        # 音乐理论知识
        ("音乐推荐原则",
         "为用户推荐音乐时应考虑：1) 用户的历史播放记录和偏好；2) 用户当前的心情和场景；3) 音乐的流行度和质量；4) 风格的多样性，避免过于单一。推荐时应该平衡用户熟悉的风格和新的探索。",
         "music_theory", "推荐,算法,个性化"),
        ("歌单策划技巧",
         "优秀的歌单应该：1) 有明确的主题（如心情、场景、风格）；2) 歌曲之间有良好的过渡和节奏变化；3) 时长适中（通常30-60分钟）；4) 包含经典和新歌的平衡；5) 考虑听众的接受度。",
         "music_theory", "歌单,策划,编排"),
    ]
    # scalars() 直接返回 title 字符串
    existing_titles = set(session.scalars(select(MusicKnowledge.title)).all())
    added = 0
    for title, content, knowledge_type, keywords in defaults:
        if title in existing_titles:
            continue
        add_knowledge(session, title, content, knowledge_type, keywords)
        added += 1
    log.info("[RAG] 默认知识库创建完成（新增 %d 条，跳过已存在 %d 条）", added, len(defaults) - added)
