import types

from triagekit.render import (fence_block, grounding_lines, issue_table_lines, llm_lines, md_code_span,
                              problem_text)


def test_llm_lines_label_the_review_as_unverified_opinion():
    lines = llm_lines({"verdict": "likely-unrelated", "summary": "Does not touch the parser.", "model": "m",
                       "problems": [{"file": "src/a.py", "issue": "stub", "evidence": "pass"},
                                    {"file": "description", "issue": "claims a fix"}],
                       "dropped": 2})
    assert lines == [
        "  llm review, unverified model opinion (m): likely-unrelated",
        "    Does not touch the parser.",
        '    - src/a.py: stub (quote: "pass")',
        "    - description: claims a fix",
        "    (2 more claims dropped: not tied to a file this PR changes, quoting text that is not in it, "
        "or malformed)",
    ]


def test_llm_lines_singular_drop_error_and_nothing():
    one = llm_lines({"verdict": "unclear", "problems": [], "dropped": 1, "model": "m"})
    assert one[-1].startswith("    (1 more claim dropped:")
    assert llm_lines({"verdict": "unclear", "problems": [], "dropped": 0, "model": "m"}) == [
        "  llm review, unverified model opinion (m): unclear"]
    assert llm_lines({"error": "TRIAGEKIT_LLM_API_KEY is not set"}) == [
        "  llm review unavailable: TRIAGEKIT_LLM_API_KEY is not set"]
    assert llm_lines(None) == []


def test_problem_text_accepts_old_string_problems():
    assert problem_text("plain") == "plain"
    assert problem_text({"file": "a.py", "issue": "x"}) == "a.py: x"


def test_grounding_lines():
    assert grounding_lines(None) == []
    g = {"checked_against": "default branch main", "checked": 3, "limitations": ["no tags"],
         "findings": [{"source": "issue", "detail": "mentions `src/x.py`, which is not in the repository"}]}
    assert grounding_lines(g) == [
        "  references not found (checked against default branch main):",
        "    - issue: mentions `src/x.py`, which is not in the repository",
        "  reference check incomplete: no tags",
    ]
    assert grounding_lines({"checked_against": "base main", "checked": 2, "findings": [],
                            "limitations": []}) == ["  references: 2 checked against base main, none missing"]


def test_issue_table_with_reasons_and_duplicates():
    r = types.SimpleNamespace(score=40, number=12, classification="needs-review", title="Crash\non start",
                              duplicate_of=3, reasons=["has a traceback"])
    lines = issue_table_lines([r], explain=True)
    assert lines[1].endswith("Crash on start (dup of #3)")
    assert lines[2].strip() == "- has a traceback"


def test_fences_and_code_spans_cannot_be_escaped():
    lines = fence_block(["``` not a fence end", "````"]).split("\n")
    assert lines[0] == "`````text" and lines[-1] == "`````"
    assert md_code_span("a `b` c").startswith("``")
