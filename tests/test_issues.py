from triagekit.issues import find_duplicates, score_issue, triage_issues

GOOD = {
    "number": 1,
    "title": "Crash on startup with config file",
    "body": "Steps to reproduce: 1. install 2. run\nVersion 1.2.3, python 3.11\n"
            "Traceback (most recent call last):\n```\nError: boom\n```\n" + "x" * 400,
    "author_association": "NONE", "comments": 7, "html_url": "u1",
}
EMPTY = {"number": 2, "title": "it broke", "body": "pls fix", "author_association": "NONE",
         "comments": 0, "html_url": "u2"}
DUPE = {"number": 3, "title": "Crash on startup with config file",
        "body": "Steps to reproduce: 1. install 2. run\nVersion 1.2.3, python 3.11\n"
                "Traceback (most recent call last):\n```\nError: boom\n```\n" + "x" * 400,
        "author_association": "NONE", "comments": 0, "html_url": "u3"}


def test_good_issue_scores_high():
    r = score_issue(GOOD)
    assert r.classification == "likely-actionable"
    assert r.score >= 70
    assert any("reproduction" in x for x in r.reasons)


def test_empty_issue_scores_low():
    r = score_issue(EMPTY)
    assert r.classification == "likely-needs-info"
    assert r.score < 40


def test_member_bonus():
    mid = {"number": 5, "title": "Weird behavior in parser",
           "body": "The parser gives unexpected output for some inputs. " * 3,
           "author_association": "NONE", "comments": 0, "html_url": "u5"}
    member = dict(mid, author_association="MEMBER")
    assert score_issue(member).score > score_issue(mid).score


def test_find_duplicates():
    dup = find_duplicates([GOOD, EMPTY, DUPE])
    assert dup == {3: 1}


def test_triage_issues_sorts_and_marks_dupes():
    class FakeClient:
        def get(self, path, params=None):
            return [GOOD, EMPTY, DUPE]
    reports = triage_issues(FakeClient(), "o/r")
    assert reports[0].number == 1
    by_num = {r.number: r for r in reports}
    assert by_num[3].duplicate_of == 1
