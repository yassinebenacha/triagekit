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


class PagingClient:
    """Mimics the issues endpoint: PRs are returned and count toward per_page."""

    def __init__(self, total=200, pr_every=2):
        self.total = total
        self.pr_every = pr_every
        self.pages = 0

    def get(self, path, params=None):
        per_page, page = params["per_page"], params["page"]
        self.pages += 1
        start = (page - 1) * per_page + 1
        batch = []
        for n in range(start, start + per_page):
            if n > self.total:
                break
            batch.append({"number": n, **({"pull_request": {}} if n % self.pr_every == 0 else {})})
        return batch


def test_fetch_issues_pages_until_limit_despite_prs():
    from triagekit.issues import fetch_issues
    c = PagingClient()
    got = fetch_issues(c, "o/r", limit=60)
    assert len(got) == 60
    assert all("pull_request" not in i for i in got)
    assert c.pages >= 2


def test_fetch_issues_stops_when_repo_is_exhausted():
    from triagekit.issues import fetch_issues
    c = PagingClient(total=5, pr_every=99)
    assert len(fetch_issues(c, "o/r", limit=50)) == 5


def test_duplicate_uses_closest_match_not_first():
    base = "parser crash startup config file version traceback error output"
    weak = base + " alpha beta gamma delta epsilon zeta eta theta"
    lst = [
        {"number": 3, "title": "parser crash", "body": weak},
        {"number": 40, "title": "parser crash", "body": base},
        {"number": 41, "title": "parser crash", "body": base},
    ]
    dup = find_duplicates(lst, threshold=0.5)
    assert dup[41] == 40  # near-identical #40, not the weak earlier #3
