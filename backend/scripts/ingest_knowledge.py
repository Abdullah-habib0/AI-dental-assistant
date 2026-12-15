"""Loads the clinic's PDFs into the knowledge base: read, chunk, embed, store.

Run it from the backend folder, after adding or changing a PDF:

    python -m scripts.ingest_knowledge

For local storage, stop the server first. For cloud storage, use a new collection name.
"""

import sys
import time
from pathlib import Path

from qdrant_client.http.exceptions import ApiException

from app.core.config import settings
from app.features.knowledge.embeddings import EmbeddingUnavailable
from app.features.knowledge.service import KnowledgeStoreUnavailable, close_knowledge_base, get_knowledge_base


def main() -> None:
    pdfs = sorted(Path(settings.knowledge_dir).glob("*.pdf"))
    if not pdfs:
        sys.exit(f"No PDFs found in {settings.knowledge_dir}")

    started = time.perf_counter()
    try:
        knowledge = get_knowledge_base()
    except RuntimeError as exc:
        if "already accessed" in str(exc):
            sys.exit("The Qdrant folder is in use - probably by the running web server. Stop it, then try again.")
        raise

    print(f"Search mode: {settings.knowledge_search}")
    try:
        per_file = knowledge.ingest(pdfs)
    finally:
        close_knowledge_base()
    for name, count in per_file.items():
        print(f"  {name:44} {count:3} chunks")
    print(f"  {'TOTAL':44} {sum(per_file.values()):3} chunks in {time.perf_counter() - started:.1f}s")


if __name__ == "__main__":
    try:
        main()
    except (EmbeddingUnavailable, KnowledgeStoreUnavailable) as exc:
        sys.exit(str(exc))
    except ApiException:
        sys.exit("Qdrant request failed. Check connectivity and the database key permissions.")
