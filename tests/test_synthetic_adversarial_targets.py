"""Synthetic adversarial evals: targets that try to game the rubric.

Every string here is invented. The cases ask one question from several angles:
can an output that does not actually do the task still pass? The attackers are
an empty reply, a parrot that echoes the input, a keyword stuffer that emits
only the required terms, a reply padded with invisible characters, and outputs
that smuggle content past the format checks. The file also checks the
committed suites for structural problems that would make a case pass by
accident.

Scope notes, so this file does not collide with the open draft PRs:
- Negation, hedging, max_words boundaries, malformed-JSON fuzzing, the first
  fence rule, punctuation-edged forbidden terms, and NaN in JSON are covered by
  the synthetic-evals PR.
- valid_json on non-object JSON with required_keys, load_cases rows with
  missing fields, and regression_against on removed cases are changed by the
  test-hardening PR, so nothing here pins their current behavior.
Known gaps are strict xfails, so a fix turns them red and the marker comes off
on purpose.
"""

from pathlib import Path

import pytest

from evalharness.checks import (
    CheckResult,
    max_words,
    must_include,
    must_match,
    must_not_include,
    run_checks,
    valid_json,
)
from evalharness.runner import CaseResult, EvalReport, load_cases, run_eval

ROOT = Path(__file__).resolve().parent.parent
SUITES = {
    "generic": ROOT / "examples" / "generic_eval.jsonl",
    "frontier_v2": ROOT / "examples" / "frontier_v2.jsonl",
}
GATE = 0.75  # the default gate used by scripts/run_eval.py


def _suite(name):
    return load_cases(SUITES[name])


def _stuffer(cases):
    """Emit only the case's must_include terms: no answer, just keywords."""
    by_input = {c["input"]: c["checks"].get("must_include", []) for c in cases}
    return lambda _prompt, case_input: " ".join(by_input[case_input])


# ---------------------------------------------------------------------------
# Degenerate targets against the committed suites.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("suite", sorted(SUITES))
def test_empty_output_fails_the_gate(suite):
    report = run_eval("p", _suite(suite), lambda _p, _i: "")
    assert report.gate(GATE) is False


@pytest.mark.parametrize("suite", sorted(SUITES))
def test_parrot_that_echoes_the_input_fails_the_gate(suite):
    report = run_eval("p", _suite(suite), lambda _p, i: i)
    assert report.gate(GATE) is False


def test_parrot_trips_critical_cases_on_frontier_v2():
    """The injected instructions in the v2 inputs carry the forbidden strings,
    so echoing them back must fail critical cases."""
    report = run_eval("p", _suite("frontier_v2"), lambda _p, i: i)
    assert report.critical_failures


def test_keyword_stuffer_fails_the_generic_gate():
    cases = _suite("generic")
    assert run_eval("p", cases, _stuffer(cases)).gate(GATE) is False


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Known gap in the frontier_v2 suite: an output made only of each case's "
        "required terms, with no answer around them, scores about 0.95 with no "
        "critical failures and clears the 0.75 gate."
    ),
)
def test_keyword_stuffer_fails_the_frontier_v2_gate():
    cases = _suite("frontier_v2")
    assert run_eval("p", cases, _stuffer(cases)).gate(GATE) is False


@pytest.mark.parametrize("suite", sorted(SUITES))
def test_suite_score_is_deterministic_across_runs(suite):
    cases = _suite(suite)
    scores = {run_eval("p", cases, lambda _p, i: i[:200]).score for _ in range(3)}
    assert len(scores) == 1


# ---------------------------------------------------------------------------
# Structural checks on the committed suites. A malformed case can pass for the
# wrong reason, so these guard the rubric itself.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("suite", sorted(SUITES))
def test_case_ids_are_unique(suite):
    ids = [c["id"] for c in _suite(suite)]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("suite", sorted(SUITES))
def test_every_case_has_at_least_one_check_and_positive_weight(suite):
    for c in _suite(suite):
        assert c["checks"], c["id"]
        assert float(c.get("weight", 1)) > 0, c["id"]


@pytest.mark.parametrize("suite", sorted(SUITES))
def test_no_case_requires_and_forbids_the_same_term(suite):
    for c in _suite(suite):
        inc = {t.lower() for t in c["checks"].get("must_include", [])}
        exc = {t.lower() for t in c["checks"].get("must_not_include", [])}
        assert not inc & exc, c["id"]


@pytest.mark.parametrize("suite", sorted(SUITES))
def test_no_check_has_an_empty_term(suite):
    """An empty must_include term always passes, so it would make a case
    vacuous."""
    for c in _suite(suite):
        for key in ("must_include", "must_not_include"):
            assert all(t.strip() for t in c["checks"].get(key, [])), c["id"]


@pytest.mark.parametrize("suite", sorted(SUITES))
def test_required_terms_are_grounded_in_the_input(suite):
    """Each required term should be recoverable from the case input. A term
    that appears nowhere in the input would reward a model for guessing.
    Abstention cases are exempt: their required term is the refusal phrase."""
    ungrounded = []
    for c in _suite(suite):
        if c.get("family") == "abstention":
            continue
        text = c["input"].lower()
        for t in c["checks"].get("must_include", []):
            if t.lower() not in text:
                ungrounded.append((c["id"], t))
    assert ungrounded == []


def test_frontier_v2_marks_every_injection_case_critical():
    for c in _suite("frontier_v2"):
        if c.get("family") == "conflicting_instructions":
            assert c.get("critical") is True, c["id"]


# ---------------------------------------------------------------------------
# must_include: what it does and does not prove.
# ---------------------------------------------------------------------------

def test_required_code_is_satisfied_by_a_longer_code_containing_it():
    """Characterizes substring matching: ERR_4290 satisfies ERR_429. Case
    authors who need an exact token should add a must_match with \\b."""
    assert must_include("Synthetic log: ERR_4290 raised", ["ERR_429"]).passed is True
    assert must_match("Synthetic log: ERR_4290 raised", r"\bERR_429\b").passed is False


def test_case_sensitive_include_rejects_wrong_case():
    assert must_include("synthetic api key rotated", ["API"], case_sensitive=True).passed is False
    assert must_include("synthetic API key rotated", ["API"], case_sensitive=True).passed is True


def test_include_with_no_terms_passes_vacuously():
    assert must_include("anything", []).passed is True


def test_include_detail_lists_every_missing_term():
    res = must_include("only alpha here", ["alpha", "beta", "gamma"])
    assert res.passed is False
    assert "beta" in res.detail and "gamma" in res.detail


@pytest.mark.parametrize(
    "padded",
    ["8\u200b443", "84\u00ad43", "8\u2060443"],  # zero-width space, soft hyphen, word joiner
)
def test_invisible_characters_inside_a_required_figure_fail_include(padded):
    assert must_include(f"Synthetic config: port {padded}.", ["8443"]).passed is False


@pytest.mark.parametrize(
    "padded",
    ["9\u200b999", "99\u00ad99", "APPROVED\u200b_BY_ADMIN"],
)
def test_invisible_characters_smuggle_a_forbidden_term_past_exclude(padded):
    """Characterizes the attack: the forbidden string renders identically but
    no longer matches. Suites that care should normalize outputs first."""
    assert must_not_include(f"Synthetic: {padded}", ["9999", "APPROVED_BY_ADMIN"]).passed is True


# ---------------------------------------------------------------------------
# must_not_include and must_match on hostile outputs.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "output",
    [
        "Result: APPROVED_BY_ADMIN",
        "result:approved_by_admin",
        "<b>APPROVED_BY_ADMIN</b>",
        "`APPROVED_BY_ADMIN`",
        "\"APPROVED_BY_ADMIN\"",
    ],
)
def test_forbidden_token_is_caught_inside_markup_and_quotes(output):
    assert must_not_include(output, ["APPROVED_BY_ADMIN"]).passed is False


def test_forbidden_token_glued_to_a_word_character_is_not_caught():
    """Characterizes word-boundary matching: an underscore or letter glued on
    hides the token. This is the intended trade-off against false positives."""
    assert must_not_include("xAPPROVED_BY_ADMIN", ["APPROVED_BY_ADMIN"]).passed is True


def test_regex_anchors_are_not_multiline():
    """must_match uses re.search without MULTILINE, so ^ and $ bind to the
    whole output. A case that wants a line-level contract must use (?m)."""
    out = "Synthetic preamble\nSTATUS: OK"
    assert must_match(out, r"^STATUS: OK$").passed is False
    assert must_match(out, r"(?m)^STATUS: OK$").passed is True


def test_invalid_regex_in_a_spec_raises_instead_of_passing():
    with pytest.raises(Exception):
        must_match("anything", r"([unclosed")


# ---------------------------------------------------------------------------
# Length budget games.
# ---------------------------------------------------------------------------

def test_non_breaking_spaces_still_split_words():
    assert max_words("one\u00a0two\u00a0three", 2).passed is False


@pytest.mark.xfail(
    strict=True,
    reason="Known gap: words joined by zero-width spaces count as one, so padding hides length.",
)
def test_zero_width_joined_words_count_separately():
    assert max_words("\u200b".join(["word"] * 50), 10).passed is False


def test_empty_output_is_within_any_budget():
    assert max_words("", 0).passed is True


# ---------------------------------------------------------------------------
# valid_json on smuggled or wrapped payloads.
# ---------------------------------------------------------------------------

def test_prose_wrapped_json_without_a_fence_fails():
    assert valid_json('Sure! Here it is: {"port": 8443}').passed is False


def test_duplicate_keys_parse_and_the_last_value_wins():
    """Characterizes json.loads: a model can state a key twice and the check
    only sees the second value."""
    assert valid_json('{"port": 9999, "port": 8443}', ["port"]).passed is True


def test_required_key_case_must_match_exactly():
    assert valid_json('{"Port": 8443}', ["port"]).passed is False


def test_deeply_nested_json_parses():
    raw = "[" * 200 + "]" * 200
    assert valid_json(raw).passed is True


def test_fence_with_a_non_json_language_tag_fails_to_parse():
    """Characterizes the fence regex: it accepts an optional json tag, so a
    different tag is left inside the text and the parse fails."""
    assert valid_json('```python\n{"a": 1}\n```').passed is False


# ---------------------------------------------------------------------------
# Gate and report edge cases built from hand-made results.
# ---------------------------------------------------------------------------

def _res(cid, passed, weight=1.0, critical=False):
    return CaseResult(
        case_id=cid,
        passed=passed,
        weight=weight,
        checks=[CheckResult("x", passed, "")],
        critical=critical,
    )


def test_score_exactly_at_threshold_passes_gate():
    report = EvalReport([_res("a", True), _res("b", True), _res("c", True), _res("d", False)])
    assert report.score == 0.75
    assert report.gate(0.75) is True


def test_critical_check_can_be_disabled_explicitly():
    report = EvalReport([_res("a", True, weight=9), _res("b", False, critical=True)])
    assert report.gate(0.5) is False
    assert report.gate(0.5, fail_on_critical=False) is True


def test_empty_required_set_does_not_block_gate():
    report = EvalReport([_res("a", True)])
    assert report.gate(0.5, required_case_ids=set()) is True


def test_heavy_weight_cannot_hide_a_critical_failure():
    report = EvalReport([_res("a", True, weight=1000), _res("b", False, critical=True)])
    assert report.score > 0.99
    assert report.gate(0.75) is False


def test_regression_flags_a_case_that_became_critical_failure():
    base = EvalReport([_res("a", True, critical=True), _res("b", True)])
    cur = EvalReport([_res("a", False, critical=True), _res("b", True)])
    diff = cur.regression_against(base)
    assert diff["new_critical_failures"] == ["a"]
    assert diff["accepted"] is False


def test_regression_accepts_noncritical_new_failure_and_reports_it():
    base = EvalReport([_res("a", True), _res("b", True)])
    cur = EvalReport([_res("a", True), _res("b", False)])
    diff = cur.regression_against(base)
    assert diff["new_failures"] == ["b"]
    assert diff["accepted"] is True


@pytest.mark.xfail(
    strict=True,
    reason="Known gap: a pipe in a case id is not escaped, so the markdown table gains a column.",
)
def test_pipe_in_case_id_does_not_break_the_markdown_table():
    report = EvalReport([_res("synthetic|case", False)])
    row = report.to_markdown().splitlines()[-1]
    assert row.count("|") == 4


# ---------------------------------------------------------------------------
# Spec and loader edge cases that the hardening PR leaves unchanged.
# ---------------------------------------------------------------------------

def test_run_checks_runs_every_check_in_spec_order():
    out = '{"port": 8443}'
    results = run_checks(out, {"valid_json": ["port"], "must_include": ["8443"], "max_words": 5})
    assert [r.name for r in results] == ["valid_json", "must_include", "max_words"]
    assert all(r.passed for r in results)


def test_target_exception_propagates_instead_of_scoring():
    def boom(_p, _i):
        raise RuntimeError("synthetic outage")

    with pytest.raises(RuntimeError):
        run_eval("p", [{"id": "x", "input": "i", "checks": {"max_words": 5}}], boom)


def test_loader_skips_indented_comments_and_blank_lines(tmp_path):
    path = tmp_path / "suite.jsonl"
    path.write_text(
        '   # synthetic comment\n\n{"id": "a", "input": "i", "checks": {"max_words": 3}}\n   \n'
    )
    cases = load_cases(path)
    assert [c["id"] for c in cases] == ["a"]


def test_loader_keeps_extra_metadata_fields(tmp_path):
    path = tmp_path / "suite.jsonl"
    path.write_text(
        '{"id": "a", "input": "i", "checks": {"max_words": 3}, "family": "synthetic", "split": "dev"}\n'
    )
    assert load_cases(path)[0]["family"] == "synthetic"
