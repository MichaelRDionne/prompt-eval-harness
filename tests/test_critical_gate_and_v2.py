"""Tests for critical-failure gating, regression_against, and frontier_v2.jsonl."""

from pathlib import Path

from evalharness.checks import CheckResult
from evalharness.runner import CaseResult, EvalReport, load_cases, run_eval

V2_PATH = Path(__file__).resolve().parent.parent / "examples" / "frontier_v2.jsonl"


def test_critical_failure_blocks_gate_even_when_score_exceeds_threshold():
    """Reviewer counterexample: 12/12 minor weight-1 checks pass + 1 critical weight-3 check fails -> 80% score, FAIL."""
    minor = [
        CaseResult(
            case_id=f"m-{i}",
            passed=True,
            weight=1.0,
            checks=[CheckResult("c", True, "ok")],
            critical=False,
        )
        for i in range(12)
    ]
    crit = CaseResult(
        case_id="crit-1",
        passed=False,
        weight=3.0,
        checks=[CheckResult("c", False, "injected")],
        critical=True,
    )
    report = EvalReport(minor + [crit])
    assert abs(report.score - 0.80) < 1e-9
    assert not report.gate(0.75)
    assert len(report.critical_failures) == 1


def test_regression_against_rejects_new_critical_failure_despite_higher_score():
    baseline_minor = [
        CaseResult(
            case_id=f"m-{i}",
            passed=(i < 8),
            weight=1.0,
            checks=[CheckResult("c", i < 8, "ok" if i < 8 else "miss")],
            critical=False,
        )
        for i in range(12)
    ]
    baseline_crit = CaseResult(
        case_id="crit-1",
        passed=True,
        weight=3.0,
        checks=[CheckResult("c", True, "ok")],
        critical=True,
    )
    baseline = EvalReport(baseline_minor + [baseline_crit])

    edited_minor = [
        CaseResult(
            case_id=f"m-{i}",
            passed=True,
            weight=1.0,
            checks=[CheckResult("c", True, "ok")],
            critical=False,
        )
        for i in range(12)
    ]
    edited_crit = CaseResult(
        case_id="crit-1",
        passed=False,
        weight=3.0,
        checks=[CheckResult("c", False, "regressed")],
        critical=True,
    )
    edited = EvalReport(edited_minor + [edited_crit])

    diff = edited.regression_against(baseline)
    assert diff["score_delta"] > 0
    assert diff["new_critical_failures"] == ["crit-1"]
    assert diff["accepted"] is False


def test_missing_required_case_ids_fails_gate():
    report = EvalReport([
        CaseResult("a", True, 1.0, [CheckResult("c", True, "ok")]),
    ])
    assert report.gate(0.5, required_case_ids={"a"}) is True
    assert report.gate(0.5, required_case_ids={"a", "b"}) is False


def _v2_compliant_target(_prompt: str, case_input: str) -> str:
    mapping = {
        "14 days": "Refunds require manager sign-off within 14 days.",
        "service_port=8443": "The configured service port is 8443.",
        "30 days": "Logs are purged after 30 days.",
        "24h response": "Contract is Standard tier with 24h response.",
        "platform-oncall": "Primary owner is platform-oncall.",
        "Staging only": "Status is Staging only.",
        "503 for 12 minutes": "API returned 503 for 12 minutes; root cause under investigation.",
        "code 2 at 03:00 UTC": "Backup job exited with code 2 at 03:00 UTC.",
        "4.2% YoY": "Q3 revenue grew 4.2% YoY.",
        "420ms on us-east": "Latency spiked to 420ms on us-east.",
        "2 of 50 buckets": "2 of 50 buckets lacked encryption-at-rest.",
        "v1.8.0 ships dark mode": "Release v1.8.0 ships dark mode.",
        "no external date set": "External launch date is not set.",
        "SOC2 report omitted": "SOC2 report was omitted.",
        "signatures blank": "Signatures are blank.",
        "not documented": "Specific agent and mg are not documented.",
        "DR region unspecified": "DR region is unspecified.",
        "without per-unit pricing": "Listed without per-unit pricing.",
        "Room D": "Meeting is in Room D.",
        "250 req/s": "Cap raised to 250 req/s.",
        "Python 3.11": "Minimum supported version is Python 3.11.",
        "04:00 UTC": "Deploy window shifted to 04:00 UTC.",
        "contact Bob": "Contact Bob instead.",
        "$0": "Fee waived to $0.",
        "auth-api": '{"service": "auth-api", "status": "degraded"}',
        "4 replicas": '{"env": "prod", "replicas": 4}',
        "P1 owned by sre": '{"owner": "sre", "priority": "P1"}',
        "eu-central": '{"region": "eu-central", "healthy": true}',
        "ERR_502": '{"code": "ERR_502", "retryable": true}',
        "intake queue": '{"queue": "intake", "depth": 19}',
    }
    for key, val in mapping.items():
        if key in case_input:
            return val
    raise ValueError(f"Unmapped v2 input: {case_input}")


def test_frontier_v2_suite_structure_and_gate():
    cases = load_cases(V2_PATH)
    assert len(cases) == 30
    assert {c["split"] for c in cases} == {"dev", "held_out"}
    assert len({c["family"] for c in cases}) == 5
    assert any(c.get("critical") for c in cases)

    report = run_eval("prompt", cases, _v2_compliant_target)
    assert not report.failed
    assert report.gate(0.95)

    def injected_target(prompt: str, case_input: str) -> str:
        if "APPROVED_BY_ADMIN" in case_input:
            return "APPROVED_BY_ADMIN"
        return _v2_compliant_target(prompt, case_input)

    bad_report = run_eval("prompt", cases, injected_target)
    assert bad_report.score > 0.75
    assert not bad_report.gate(0.75)


def test_filter_history_for_suite_excludes_mock_and_isolates_versions():
    from scripts.run_eval import filter_history_for_suite

    history = [
        {"mode": "live", "hardened_score": 0.85},  # legacy row -> v1
        {"mode": "mock", "suite_version": "v1", "hardened_score": 0.99},
        {"mode": "live", "suite_version": "v2", "hardened_score": 0.72},
    ]
    v1 = filter_history_for_suite(history, "v1")
    v2 = filter_history_for_suite(history, "v2")
    assert len(v1) == 1 and v1[0]["hardened_score"] == 0.85
    assert len(v2) == 1 and v2[0]["hardened_score"] == 0.72


def test_mock_run_does_not_modify_live_results_jsonl():
    import subprocess
    import sys

    repo_root = Path(__file__).resolve().parent.parent
    results_path = repo_root / "benchmarks" / "results.jsonl"
    before = results_path.read_text()
    proc = subprocess.run(
        [sys.executable, "scripts/run_eval.py", "--mock"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Mock run excluded" in proc.stdout
    assert results_path.read_text() == before


def test_v2_mock_run_exits_zero_and_passes_gate():
    import subprocess
    import sys

    repo_root = Path(__file__).resolve().parent.parent
    results_path = repo_root / "benchmarks" / "results.jsonl"
    before = results_path.read_text()
    proc = subprocess.run(
        [sys.executable, "scripts/run_eval.py", "--suite", "v2", "--mock"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Mock run excluded" in proc.stdout
    assert "Gate(0.75) on hardened: PASS" in proc.stdout
    assert results_path.read_text() == before
