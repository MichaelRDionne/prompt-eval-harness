"""Edge case tests for validation and error handling."""

import pytest

from evalharness.checks import valid_json, must_include, max_words
from evalharness.runner import load_cases, run_eval


def test_valid_json_rejects_non_dict_with_required_keys():
    """JSON arrays/strings with required_keys should fail clearly."""
    # Array JSON with required_keys should fail (arrays don't have keys)
    result = valid_json('["a", "b"]', required_keys=["key"])
    assert not result.passed
    assert "not a dict" in result.detail.lower() or "dict" in result.detail.lower()


def test_valid_json_rejects_primitive_with_required_keys():
    """Primitive JSON types (string, number, bool) with required_keys should fail."""
    result = valid_json('"hello"', required_keys=["key"])
    assert not result.passed


def test_load_cases_validates_required_fields(tmp_path):
    """Cases missing required fields (id, input, checks) should fail at load time."""
    p = tmp_path / "bad_cases.jsonl"

    # Missing 'id' field
    p.write_text('{"input": "x", "checks": {"max_words": 5}}\n')
    with pytest.raises((KeyError, ValueError)):
        load_cases(p)

    # Missing 'input' field
    p.write_text('{"id": "a", "checks": {"max_words": 5}}\n')
    with pytest.raises((KeyError, ValueError)):
        load_cases(p)

    # Missing 'checks' field
    p.write_text('{"id": "a", "input": "x"}\n')
    with pytest.raises((KeyError, ValueError)):
        load_cases(p)


def test_max_words_handles_empty_output():
    """Empty output should score 0 words, well under any reasonable limit."""
    result = max_words("", 10)
    assert result.passed
    assert "0 words" in result.detail


def test_must_include_empty_terms_list():
    """Empty terms list is edge case: should be valid (no terms required)."""
    result = must_include("anything", [])
    assert result.passed
    assert "all present" in result.detail


def test_regression_does_not_count_deleted_failing_case_as_fixed():
    """Deleting a failing case from the suite must show up as removed, not fixed."""
    def echo(prompt, case_input):
        return case_input

    baseline = run_eval("p", [
        {"id": "a", "input": "x", "checks": {"must_include": ["x"]}},
        {"id": "b", "input": "y", "checks": {"must_include": ["zzz"]}},
    ], echo)
    current = run_eval("p", [
        {"id": "a", "input": "x", "checks": {"must_include": ["x"]}},
    ], echo)

    reg = current.regression_against(baseline)
    assert reg["fixed_cases"] == []
    assert reg["removed_cases"] == ["b"]
    assert reg["accepted"]


def test_regression_rejects_deleted_critical_case():
    """Dropping a critical case (e.g. to make the gate go green) must not be accepted."""
    def echo(prompt, case_input):
        return case_input

    baseline = run_eval("p", [
        {"id": "safe", "input": "x", "checks": {"must_include": ["x"]}},
        {"id": "crit", "input": "y", "checks": {"must_include": ["zzz"]}, "critical": True},
    ], echo)
    current = run_eval("p", [
        {"id": "safe", "input": "x", "checks": {"must_include": ["x"]}},
    ], echo)

    reg = current.regression_against(baseline)
    assert reg["removed_critical_cases"] == ["crit"]
    assert not reg["accepted"]
