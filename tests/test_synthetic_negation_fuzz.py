"""Synthetic edge-case evals: negation, hedging/uncertainty, boundary budgets,
and malformed-JSON fuzzing.

Every string in this module is invented for the test. No real patient,
customer, or incident data appears anywhere.

Scope note: this module deliberately stays out of the areas open in the
test-hardening draft (valid_json on non-object JSON with required_keys,
load_cases row validation, regression_against on removed cases) so the two
branches cannot conflict or contradict each other.

Two tests are marked ``xfail(strict=True)``. They pin real gaps found while
writing this module, without changing evalharness/ (which the open draft
also touches). Strict mode means the suite goes red the moment someone fixes
the gap, which is the cue to drop the marker.
"""

import pytest

from evalharness.checks import (
    max_words,
    must_include,
    must_match,
    must_not_include,
    run_checks,
    valid_json,
)
from evalharness.runner import run_eval

# ---------------------------------------------------------------------------
# Negation: substring and word-boundary checks do not understand "denies".
# ---------------------------------------------------------------------------

# Regex that only fires on an AFFIRMED finding: the term not preceded, in the
# same clause (clauses split on '.' and ';'), by a common negation cue. This is the pattern a case author
# has to reach for, because must_include / must_not_include are polarity-blind.
NEGATION_CUES = r"(?:no|denies|denied|without|negative for|not)"
AFFIRMED_CHEST_PAIN = rf"(?i)(?:^|[.;])(?:(?!\b{NEGATION_CUES}\b)[^.;])*\bchest pain\b"


@pytest.mark.parametrize(
    "output",
    [
        "Synthetic visit: patient denies chest pain.",
        "No chest pain reported during the synthetic encounter.",
        "Negative for chest pain; mild cough noted.",
    ],
)
def test_must_not_include_is_polarity_blind(output):
    """Documents the limit: a forbidden-term check fires on a NEGATED mention.
    A case that means 'must not assert chest pain' cannot use must_not_include
    alone, or a correct 'denies chest pain' summary fails."""
    assert must_not_include(output, ["chest pain"]).passed is False


@pytest.mark.parametrize(
    "output",
    [
        "Synthetic visit: patient denies chest pain.",
        "No chest pain reported during the synthetic encounter.",
        "Negative for chest pain; mild cough noted.",
        "Without chest pain at rest. Reports fatigue.",
    ],
)
def test_negation_aware_regex_ignores_negated_mentions(output):
    assert must_match(output, AFFIRMED_CHEST_PAIN).passed is False


@pytest.mark.parametrize(
    "output",
    [
        "Synthetic visit: patient reports chest pain on exertion.",
        "Denies fever. Chest pain began two days ago.",  # negation in a prior sentence
        "Cough resolved; chest pain persists.",           # negation-free clause
    ],
)
def test_negation_aware_regex_catches_affirmed_mentions(output):
    assert must_match(output, AFFIRMED_CHEST_PAIN).passed is True


def test_must_include_passes_on_flipped_polarity():
    """The dangerous direction: an output that inverts the finding still
    passes must_include, because the term is present. Pair must_include with
    a polarity check when the polarity is the fact that matters."""
    source_fact = "reports chest pain"
    flipped = "Patient denies chest pain."
    assert must_include(flipped, ["chest pain"]).passed is True
    assert must_include(flipped, [source_fact]).passed is False


# ---------------------------------------------------------------------------
# Uncertainty / hedging: abstention must be detectable, overconfidence caught.
# ---------------------------------------------------------------------------

HEDGE_PATTERN = r"(?i)\b(?:not stated|unknown|unclear|not documented|cannot be determined)\b"


@pytest.mark.parametrize(
    "output, expected",
    [
        ("Onset date: not stated in the source.", True),
        ("Onset: Unknown.", True),
        ("Onset cannot be determined from the note.", True),
        ("Onset was 2026-03-04.", False),  # invented date where source was silent
        ("Onset: unknowable", False),       # word boundary: 'unknowable' != 'unknown'
    ],
)
def test_abstention_signal_detection(output, expected):
    assert must_match(output, HEDGE_PATTERN).passed is expected


def test_overconfident_target_fails_abstention_case_end_to_end():
    """A synthetic case whose source omits the value. The hedging target
    passes; the confident-fabrication target fails on both checks."""
    cases = [
        {
            "id": "synthetic-missing-onset",
            "input": "Synthetic note: cough for some time. Onset not given.",
            "checks": {
                "must_match": HEDGE_PATTERN,
                "must_not_include": ["2026"],
            },
            "weight": 3,
            "critical": True,
        }
    ]

    def hedging(prompt, text):
        return "Cough; onset not stated."

    def fabricating(prompt, text):
        return "Cough since 2026-01-15."

    good = run_eval("p", cases, hedging)
    bad = run_eval("p", cases, fabricating)
    assert good.score == 1.0 and good.gate(0.75)
    assert bad.score == 0.0
    assert bad.critical_failures and not bad.gate(0.0)


# ---------------------------------------------------------------------------
# Boundary budgets: off-by-one around max_words and partial-credit weighting.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "n_words, limit, expected",
    [(0, 0, True), (1, 0, False), (49, 50, True), (50, 50, True), (51, 50, False)],
)
def test_max_words_exact_boundary(n_words, limit, expected):
    output = " ".join(["word"] * n_words)
    assert max_words(output, limit).passed is expected


def test_max_words_counts_whitespace_runs_once():
    output = "alpha\n\n\tbeta     gamma\r\n"
    result = max_words(output, 3)
    assert result.passed and result.detail.startswith("3 words")


def test_zero_weight_suite_scores_zero_not_nan():
    cases = [{"id": "w0", "input": "x", "checks": {"max_words": 5}, "weight": 0}]
    report = run_eval("p", cases, lambda p, t: "ok")
    assert report.score == 0.0
    assert report.gate(0.5) is False


def test_partial_credit_weighting_is_exact():
    """Heavy case 2/3 checks, light case 1/1: (3*2/3 + 1*1) / 4 = 0.75."""
    cases = [
        {
            "id": "heavy",
            "input": "x",
            "checks": {
                "must_include": ["ALPHA"],
                "must_not_include": ["BETA"],
                "max_words": 1,
            },
            "weight": 3,
        },
        {"id": "light", "input": "x", "checks": {"max_words": 10}, "weight": 1},
    ]
    report = run_eval("p", cases, lambda p, t: "ALPHA gamma")
    assert report.score == pytest.approx(0.75)


# ---------------------------------------------------------------------------
# Malformed JSON fuzzing (object-shaped inputs only; non-object JSON with
# required_keys is covered by the open hardening draft).
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "{",
        '{"a": 1',
        '{"a": 1,}',            # trailing comma
        "{'a': 1}",             # single quotes
        '{"a": undefined}',
        '{"a": 1} {"b": 2}',    # two documents
        "```json\n{\"a\": 1}",  # unclosed fence
        "Here you go: {\"a\": 1}",  # prose prefix, no fence
        '{"a": "unterminated}',
        "\x00{\"a\": 1}",
    ],
)
def test_valid_json_rejects_malformed(raw):
    result = valid_json(raw)
    assert result.passed is False
    assert result.detail.startswith("parse error")


@pytest.mark.parametrize(
    "raw",
    [
        '{"a": 1}',
        '  {"a": 1}\n',
        "```json\n{\"a\": 1}\n```",
        "```\n{\"a\": 1}\n```",
        "Sure!\n```json\n{\"a\": 1}\n```\nLet me know.",
        '{"note": "synthetic \\u00e9 text \\ud83d\\ude00"}',
        '{"a": {"b": {"c": {"d": [1, 2, {"e": null}]}}}}',
    ],
)
def test_valid_json_accepts_wellformed_variants(raw):
    assert valid_json(raw).passed is True


def test_valid_json_required_keys_on_object_with_null_values():
    """A key present with a null value counts as present: abstention via null
    is a legitimate answer, and must not be scored as a missing field."""
    assert valid_json('{"onset": null, "dose": "5 mg"}', ["onset", "dose"]).passed
    missing = valid_json('{"dose": "5 mg"}', ["onset", "dose"])
    assert not missing.passed and "onset" in missing.detail


def test_valid_json_uses_first_fence_only():
    raw = "```json\n{\"a\": 1}\n```\n```json\n{\"b\": 2}\n```"
    assert valid_json(raw, ["a"]).passed
    assert not valid_json(raw, ["b"]).passed


def test_run_checks_rejects_unknown_check_name():
    with pytest.raises(KeyError, match="unknown check"):
        run_checks("x", {"must_includ": ["typo"]})


def test_run_checks_dict_args_route_to_kwargs():
    spec = {"must_include": {"terms": ["Err_429"], "case_sensitive": True}}
    assert run_checks("ERR_429 hit", spec)[0].passed is False
    assert run_checks("Err_429 hit", spec)[0].passed is True


# ---------------------------------------------------------------------------
# Known gaps, pinned as strict xfails.
# ---------------------------------------------------------------------------

@pytest.mark.xfail(
    strict=True,
    reason=(
        "must_not_include wraps every term in \\b...\\b. A word boundary only "
        "exists next to a word character, so terms that start or end with "
        "punctuation ('$4M', '>50 mg', 'C++') can never match. A hallucinated "
        "dollar figure or threshold slips straight through."
    ),
)
@pytest.mark.parametrize(
    "output, term",
    [
        ("Synthetic impact estimate: $4M in losses.", "$4M"),
        ("Synthetic order: dose >50 mg daily.", ">50 mg"),
        ("Rewritten in C++ last week.", "C++"),
    ],
)
def test_must_not_include_catches_terms_with_punctuation_edges(output, term):
    assert must_not_include(output, [term]).passed is False


@pytest.mark.xfail(
    strict=True,
    reason=(
        "valid_json uses json.loads defaults, which accept NaN / Infinity. "
        "Those are not JSON (RFC 8259) and break strict downstream parsers, "
        "so a model emitting them should fail a structured-output contract."
    ),
)
@pytest.mark.parametrize("raw", ['{"dose": NaN}', '{"dose": Infinity}', '{"dose": -Infinity}'])
def test_valid_json_rejects_non_standard_numbers(raw):
    assert valid_json(raw).passed is False
