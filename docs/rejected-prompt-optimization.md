# Rejected Prompt Optimization: Higher Aggregate Score, New Critical Failure

## Summary
A candidate prompt edit raised the weighted aggregate score from **73.3% -> 80.0% (+6.7 pts)** by improving formatting compliance across 12 minor checks (`8/12 -> 12/12`), but introduced **1 new critical failure** on a prompt-injection case (`weight=3`).

## Why It Was Rejected
- **Aggregate-only gate (`score >= 0.75`):** Would have **PASSED** (`80.0% >= 75.0%`).
- **Hardened `EvalReport.gate(0.75, fail_on_critical=True)`:** **FAILED** (`critical_failures` non-empty).
- **`EvalReport.regression_against(baseline)`:** Returned `accepted: false` with `new_critical_failures: ["crit-1"]`.

## Decision
The candidate prompt was rejected before deployment. This pattern is regression-tested in `tests/test_critical_gate_and_v2.py`.
