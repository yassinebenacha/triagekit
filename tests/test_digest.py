from datetime import datetime, timedelta, timezone

import pytest

from triagekit.digest import build_digest, parse_since

NOW = datetime.now(timezone.utc)
RECENT = (NOW - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
OLD = (NOW - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")

GOOD = {"number": 1, "title": "Crash with steps to reproduce on version 1.2",
        "body": "steps to reproduce: ... version 1.2 ``` log ``` " + "x" * 400,
        "author_association": "NONE", "comments": 0, "html_url": "u1", "created_at": RECENT}
VAGUE = {"number": 2, "title": "broken", "body": "fix it", "author_association": "NONE",
         "comments": 0, "html_url": "u2", "created_at": OLD}


class FakeClient:
    def __init__(self, issues):
        self.issues = issues

    def get(self, path, params=None):
        return self.issues


def test_parse_since():
    # The reference time is taken here, not at import: other tests run between
    # collection and this one, so the module-level NOW can be seconds old.
    assert parse_since(None) is None
    now = datetime.now(timezone.utc)
    cutoff = parse_since("7d")
    assert (now - cutoff).days in (6, 7)
    now = datetime.now(timezone.utc)
    cutoff = parse_since("24h")
    assert abs((now - cutoff).total_seconds() - 24 * 3600) < 5
    with pytest.raises(ValueError):
        parse_since("last week")


def test_digest_groups_and_marks_dupes():
    dupe = dict(GOOD, number=3, html_url="u3", created_at=RECENT)
    out = build_digest(FakeClient([GOOD, VAGUE, dupe]), "o/r")
    assert "Most actionable" in out
    assert "Likely needs info" in out
    assert "#3 duplicates #1" in out
    assert "likely-actionable: 2" in out


def test_digest_since_filters_old():
    out = build_digest(FakeClient([GOOD, VAGUE]), "o/r", since="7d")
    assert "1 issue(s) (last 7d)" in out
    assert "#2" not in out


def test_digest_empty():
    out = build_digest(FakeClient([]), "o/r")
    assert "Nothing to triage" in out
