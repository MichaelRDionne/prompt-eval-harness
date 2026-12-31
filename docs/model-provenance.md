# Model Provenance

- **Pinned live checkpoint (`benchmarks/results.jsonl`, `v1` series):** `claude-haiku-4-5-20251001` at `temperature=0`, `k=3` samples per case per condition (naive baseline vs. hardened system prompt).
- **Offline suite (`examples/frontier_v2.jsonl`, 30 synthetic cases):** Executed offline in `pytest` and via `--suite v2 --mock` (excluded from the continuous `v1` trend file).
- **Gate semantics:** `EvalReport.gate(threshold)` enforces a weighted aggregate threshold; passing `fail_on_critical=True` overrides the weighted score and blocks any run where a `critical: true` case fails.
