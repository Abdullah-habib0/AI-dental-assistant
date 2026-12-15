"""A search address for trying the knowledge base out, e.g. from the /docs page.

The AI agent doesn't use this - it calls the knowledge base directly.
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.core.rate_limiting import search_per_minute
from app.features.knowledge.embeddings import EmbeddingUnavailable
from app.features.knowledge.service import (
    KnowledgeIndexOutdated,
    KnowledgeNotIngested,
    KnowledgeStoreUnavailable,
    get_knowledge_base,
)

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


class PassageOut(BaseModel):
    document: str
    heading: str
    text: str
    source: str
    pages: list[int]
    score: float


@router.get("/search", response_model=list[PassageOut], dependencies=[Depends(search_per_minute)])
async def search(q: str = Query(min_length=1, max_length=1000), limit: int = Query(4, ge=1, le=10)):
    """Chunks that best match the question. An empty list means nothing was relevant enough."""
    try:
        knowledge = await asyncio.to_thread(get_knowledge_base)
        return await knowledge.search(q, limit=limit)
    except (EmbeddingUnavailable, KnowledgeNotIngested, KnowledgeIndexOutdated, KnowledgeStoreUnavailable) as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
