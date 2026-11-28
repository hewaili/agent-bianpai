"""重建全部文档切片的向量索引（切换到本地 BGE 后执行一次）。

用法：
    cd backend
    uv run python -m app.scripts.reindex_embeddings
"""

from __future__ import annotations

import asyncio
import sys

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from sqlalchemy import func, select, update  # noqa: E402

from app.adapters.llm.embeddings import embed_texts, embedding_provider_info  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.db.models import DocumentChunk, KnowledgeBase  # noqa: E402
from app.modules.dms_kb.text_index import segment_for_index  # noqa: E402


async def main() -> None:
    async with SessionLocal() as db:
        chunks = list(
            (await db.execute(select(DocumentChunk).order_by(DocumentChunk.created_at)))
            .scalars()
            .all()
        )
        print(f"待重建切片：{len(chunks)}")
        batch_size = 16
        done = 0
        for i in range(0, len(chunks), batch_size):
            part = chunks[i : i + batch_size]
            vectors = await embed_texts([c.content for c in part])
            for chunk, vector in zip(part, vectors):
                chunk.embedding = vector
                chunk.content_tsv = func.to_tsvector(
                    "simple", segment_for_index(chunk.content)
                )
            await db.commit()
            done += len(part)
            print(f"  reindexed {done}/{len(chunks)}")
        await db.execute(
            update(KnowledgeBase).values(embedding_model=settings.local_embedding_model)
        )
        await db.commit()
        print("完成：", embedding_provider_info())


if __name__ == "__main__":
    asyncio.run(main())
