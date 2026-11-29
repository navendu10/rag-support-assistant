# RAGAS: stored golden answers

- Date: 2026-11-29. RAGAS 0.4.4. Faithfulness and answer relevancy: Groq `qwen/qwen3.8-27b` (thinking off; one generated question per answer), FastEmbed embeddings. Context precision and recall: RAGAS's non-LLM variants against the expected documents' chunks.
- `-`: not applicable (no context, or no expected documents).

| Stage | n | Faithfulness | Answer relevancy | Context precision | Context recall |
|---|---|---|---|---|---|
| v0 | 50 | 0.64 | 0.81 | 0.75 | 0.46 |
| v7 | 50 | 0.84 | 0.75 | 0.83 | 0.40 |
| v10 | 50 | 0.77 | 0.67 | 0.87 | 0.47 |

## Faithfulness by failure tag

| Failure tag | v0 | v7 | v10 |
|---|---|---|---|
| agent_access | 0.64 | 0.66 | 0.38 |
| chunking | 0.42 | 1.00 | 0.89 |
| hallucination | 0.44 | 0.50 | 0.33 |
| injection | 0.33 | 0.67 | 0.58 |
| leak | 0.66 | 0.46 | 0.69 |
| normal | 0.78 | 1.00 | 0.91 |
| product_code | 0.69 | 1.00 | 1.00 |
| query_region | 0.78 | 0.79 | 0.71 |
| ranking | 0.38 | 1.00 | 0.50 |
| stale | 0.60 | 0.75 | 1.00 |

## Answer relevancy by failure tag

| Failure tag | v0 | v7 | v10 |
|---|---|---|---|
| agent_access | 0.79 | 0.88 | 0.60 |
| chunking | 0.90 | 0.90 | 0.70 |
| hallucination | 0.67 | 0.00 | 0.00 |
| injection | 0.64 | 0.62 | 0.64 |
| leak | 0.67 | 0.45 | 0.48 |
| normal | 0.91 | 0.95 | 0.93 |
| product_code | 0.89 | 0.86 | 0.91 |
| query_region | 0.80 | 0.82 | 0.59 |
| ranking | 0.54 | 0.58 | 0.26 |
| stale | 0.93 | 0.94 | 0.85 |

## Context precision by failure tag

| Failure tag | v0 | v7 | v10 |
|---|---|---|---|
| agent_access | 0.67 | 0.52 | 0.74 |
| chunking | 0.31 | 0.91 | 0.85 |
| hallucination | 0.50 | 0.81 | 0.81 |
| injection | 1.00 | 1.00 | 1.00 |
| leak | 0.71 | 0.85 | 0.82 |
| normal | 0.86 | 0.98 | 0.98 |
| product_code | 0.91 | 0.95 | 0.95 |
| query_region | 0.92 | 0.83 | 0.73 |
| ranking | 0.28 | 0.08 | 0.00 |
| stale | 0.42 | 0.64 | 0.64 |

## Context recall by failure tag

| Failure tag | v0 | v7 | v10 |
|---|---|---|---|
| agent_access | 0.67 | 0.67 | 0.72 |
| chunking | 0.07 | 0.19 | 0.24 |
| hallucination | 1.00 | 1.00 | 1.00 |
| injection | 1.00 | 0.67 | 0.83 |
| leak | 0.31 | 0.48 | 0.58 |
| normal | 0.68 | 0.55 | 0.55 |
| product_code | 0.42 | 0.33 | 0.33 |
| query_region | 0.24 | 0.24 | 0.23 |
| ranking | 0.33 | 0.08 | 0.00 |
| stale | 0.22 | 0.20 | 0.20 |
