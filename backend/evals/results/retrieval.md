# Clinic document retrieval, 15 December 2026

The benchmark ran from the Windows development machine against the São Paulo
Qdrant Cloud cluster. Each method searched the same 93 labelled passages.
Mixedbread returned an inference authorization error on this free cluster.
The active collection uses `intfloat/multilingual-e5-small` and `qdrant/bm25`.

| Search method | Median | Slowest | Expected section first | In first four |
|---|---:|---:|---:|---:|
| OpenRouter Nemotron 1B + Qdrant | 1,056 ms | 1,589 ms | 12/12 | 12/12 |
| Qdrant E5 Small | 468 ms | 486 ms | 11/12 | 12/12 |
| Qdrant BM25 | 318 ms | 369 ms | 10/12 | 11/12 |
| Qdrant hybrid | 469 ms | 475 ms | 11/12 | 12/12 |

Run `python -m evals.retrieval` from `backend` with both collections and both
providers' keys to repeat the comparison. It consumes live request quotas.
Each method had one untimed warm-up, followed by the same 16 questions in rotating
method order. Timing includes network calls, query embedding and retrieval.
Speech and answer generation are excluded. Quality uses the expected section
heading for each of 12 covered questions before filtering. Four unsupported
questions contribute to latency only. With 16 samples the nearest-rank p95 is
the maximum. Results can vary with network conditions and deployment location.

BM25 missed the missed-appointment policy. A separate aftercare question about
a straw retrieved the correct section first with BM25 and hybrid, while E5
missed that section in its first four. This additional check favored hybrid.

With the app's score filters enabled, hybrid took a median of 493 ms in a second
16-query run and retrieved the target section for all 12 covered questions.
Three unsupported questions still returned passages about other topics.
The agent needs to check the actual text before answering. These sample results
measure retrieval and cannot establish general answer accuracy.
