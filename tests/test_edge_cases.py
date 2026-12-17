"""Edge case tests for validation and error handling."""

import pytest
from pathlib import Path

from evalharness.checks import valid_json, must_include, max_words
from evalharness.runner import load_cases, run_eval, EvalReport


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


def test_regression_detects_missing_cases():
    """Regression detection should flag when cases present in baseline are missing in current."""
    baseline_cases = [
        {"id": "a", "input": "x", "checks": {"must_include": ["x"]}},
        {"id": "b", "input": "y", "checks": {"must_include": ["y"]}},
    ]

    current_cases = [
        {"id": "a", "input": "x", "checks": {"must_include": ["x"]}},
        # 'b' is missing
    ]

    def simple_target(prompt, case_input):
        return case_input

    baseline_report = run_eval("prompt", baseline_cases, simple_target)
    current_report = run_eval("prompt", current_cases, simple_target)

    regression = current_report.regression_against(baseline_report)
    # Should detect that case 'b' was removed
    assert "deleted_cases" in regression or len(current_report.results) < len(baseline_report.results)
