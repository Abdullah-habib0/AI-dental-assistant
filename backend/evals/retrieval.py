"""Run from backend with python -m evals.retrieval. Uses live, free model quotas."""

import math
import statistics
import time
from contextlib import closing

from app.core.config import settings
from app.features.knowledge.embeddings import Embedder, EmbeddingUnavailable
from app.features.knowledge.inference import HostedIndex
from app.features.knowledge.vector_store import (
    KnowledgeStoreUnavailable, VectorStore, cloud_client,
)

# Each expected section is selected from the PDFs before running retrieval.
# Empty expectations are questions the clinic documents do not answer.
CASES = [
    ("How much notice do I need to give to cancel without being charged?", ("Cancelling or moving an appointment",)),
    ("Is there anywhere to park near the clinic?", ("Getting to the practice",)),
    ("Can you bill my insurance company directly?", ("Dental insurance", "Dental insurance: how it works at Bright Smile Dental")),
    ("What happens if I miss my appointment without telling you?", ("Missed appointments",)),
    ("Can I be sedated for my treatment? I get really nervous.", ("If you are nervous about the dentist",)),
    ("Can I get a copy of my dental records?", ("Seeing your dental records",)),
    ("Do you open on Saturdays?", ("Opening hours",)),
    ("Can I get in without climbing stairs?", ("Accessibility",)),
    ("What if I arrive twenty minutes late?", ("Arriving late",)),
    ("How long does my first visit take?", ("Your first visit",)),
    ("Do you offer NHS dental treatment?", ("Is Bright Smile Dental an NHS practice?",)),
    ("Who do I write to if I want to make a formal complaint?", ("Making a complaint",)),
    ("What is the Wi-Fi password in the waiting room?", ()),
    ("Do you offer Invisalign?", ()),
    ("Can you book me a taxi?", ()),
    ("What is the capital of France?", ()),
]


def benchmark(index: HostedIndex, baseline: VectorStore, embedder: Embedder):
    modes = ["openrouter", "e5", "bm25", "hybrid"]
    results = {mode: [] for mode in modes}
    # One warmup for each path, then rotate ordering to distribute network variation.
    for i, (question, expected) in enumerate([("How do I register?", ()), *CASES]):
        offset = i % len(modes)
        for mode in modes[offset:] + modes[:offset]:
            start = time.perf_counter()
            try:
                if mode == "openrouter":
                    hits = baseline.search(embedder.embed_query(question), 4, -math.inf, embedder.name)
                else:
                    hits = index.search(question, 4, -math.inf, mode=mode)
            except (EmbeddingUnavailable, KnowledgeStoreUnavailable) as exc:
                print(i, mode, str(exc), flush=True)
                continue
            ms = round((time.perf_counter() - start) * 1000)
            if i == 0:
                continue
            rank = next((n for n, (_, p) in enumerate(hits, 1) if p["heading"] in expected), None)
            best = hits[0][0] if hits else 0
            match = hits[rank - 1][0] if rank else 0
            results[mode].append((ms, rank, bool(expected)))
            print(i, mode, ms, rank or "-", round(best, 4), round(match, 4), flush=True)
    print("mode, successes, median ms, p95 ms, first, top four, covered queries")
    for mode, rows in results.items():
        if rows:
            times = sorted(row[0] for row in rows)
            ranks = [rank for _, rank, covered in rows if covered]
            print(mode, len(rows), statistics.median(times), times[math.ceil(.95 * len(times)) - 1],
                  ranks.count(1), sum(bool(rank) for rank in ranks), len(ranks))


if __name__ == "__main__":
    key = settings.qdrant_api_key
    url = settings.qdrant_url
    embedder = Embedder("nvidia/nemotron-3.5-embed-1b:free", settings.openrouter_api_key)
    with closing(cloud_client(url, key, inference=True)) as client, closing(cloud_client(url, key)) as old:
        benchmark(HostedIndex(client, settings.knowledge_collection),
                  VectorStore(old, settings.openrouter_collection, cloud=True), embedder)
