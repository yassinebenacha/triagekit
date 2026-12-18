from datetime import datetime, timezone

import pytest

from triagekit import rep as repmod
from triagekit.render import rep_lines
from triagekit.rep import build_reputation

NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)
# Wording that judges intent or character must never reach a public comment.
JUDGMENTAL = ("spray", "slop", "spam", "good-faith", "bad actor", "suspicious", "malicious",
              "classic", "mass-submission")


class FakeClient:
    def __init__(self, age_days=100, total=40, merged=2, closed=30, recent=35, repos=25,
                 user_type="User", incomplete=False):
        self.counts = {"total": total, "merged": merged, "closed": closed, "recent": recent}
        self.repos = repos
        self.age_days = age_days
        self.user_type = user_type
        self.incomplete = incomplete
        self.items = None
        self.queries = []

    def get(self, path, params=None):
        if path.startswith("/users/"):
            created = "2026-08-28T00:00:00Z" if self.age_days == 100 else "2020-01-01T00:00:00Z"
            return {"created_at": created, "public_repos": 3, "followers": 1, "type": self.user_type}
        q = params["q"]
        self.queries.append(q)
        extra = {"incomplete_results": self.incomplete}
        if "is:merged" in q:
            return {"total_count": self.counts["merged"], **extra}
        if "is:unmerged" in q:
            return {"total_count": self.counts["closed"], **extra}
        if "created:>=" in q:
            return {"total_count": self.counts["recent"], **extra}
        items = self.items if self.items is not None else [
            {"repository_url": f"url{r}"} for r in range(min(self.repos, 100))]
        return {"total_count": self.counts["total"], "items": items, **extra}


def test_mostly_unmerged():
    rep = build_reputation(FakeClient(), "x", now=NOW)
    assert rep.classification == "mostly unmerged"
    assert (rep.merged_prs, rep.closed_unmerged_prs, rep.open_prs, rep.decided_prs) == (2, 30, 8, 32)
    assert rep.merge_rate == 2 / 32
    assert rep.reasons[0] == "2 of 32 decided PRs merged (6%): below 15% with at least 15 decided PRs"


def test_open_prs_do_not_count_as_rejections():
    # 40 PRs, 2 merged, only 3 closed without merge: 35 are simply waiting for review.
    rep = build_reputation(FakeClient(total=40, merged=2, closed=3, recent=5, age_days=2000), "x", now=NOW)
    assert rep.open_prs == 35
    assert rep.decided_prs == 5
    assert rep.classification != "mostly unmerged"


def test_own_repositories_are_excluded_from_every_query():
    c = FakeClient()
    build_reputation(c, "someone", now=NOW)
    assert c.queries and all("author:someone -user:someone" in q for q in c.queries)


def test_high_recent_volume():
    rep = build_reputation(FakeClient(total=40, merged=10, closed=5, recent=35), "x", now=NOW)
    assert rep.classification == "high recent volume"
    assert "35 PRs opened in the last 90 days" in rep.reasons[0]


def test_mostly_merged():
    rep = build_reputation(FakeClient(total=20, merged=12, closed=4, recent=3, repos=4, age_days=2000),
                           "dev", now=NOW)
    assert rep.classification == "mostly merged"
    assert rep.merge_rate == 0.75


def test_no_history_skips_the_count_queries():
    c = FakeClient(total=0, merged=0, closed=0, recent=0, repos=0)
    rep = build_reputation(c, "newbie", now=NOW)
    assert rep.classification == "no PR history"
    assert rep.merge_rate == 0.0
    assert len(c.queries) == 1


def test_bot_is_automated_and_not_searched():
    c = FakeClient(user_type="Bot")
    rep = build_reputation(c, "dependabot[bot]", now=NOW)
    assert rep.classification == "automated account"
    assert c.queries == []


def test_incomplete_search_results_are_disclosed():
    rep = build_reputation(FakeClient(incomplete=True), "x", now=NOW)
    assert rep.search_incomplete is True
    assert any("incomplete results" in r for r in rep.reasons)


def test_avg_comments_signal():
    c = FakeClient()
    c.items = [{"repository_url": f"url{r}", "comments": r % 3} for r in range(25)]
    rep = build_reputation(c, "x", now=NOW)
    assert rep.avg_comments == round(sum(r % 3 for r in range(25)) / 25, 1)
    assert rep.sample_size == 25


@pytest.mark.parametrize("kw", [
    {}, dict(total=40, merged=10, closed=5, recent=35), dict(total=20, merged=12, closed=4, age_days=2000),
    dict(total=0, merged=0, closed=0, recent=0), dict(user_type="Bot"), dict(total=8, merged=2, closed=2),
])
def test_no_judgmental_wording_anywhere(kw):
    rep = build_reputation(FakeClient(**kw), "someone", now=NOW)
    text = " ".join(rep_lines(rep)).lower() + " " + rep.classification
    assert not [w for w in JUDGMENTAL if w in text], text


def test_rendered_lines_show_all_three_outcomes_and_the_disclaimer():
    lines = rep_lines(build_reputation(FakeClient(), "x", now=NOW))
    assert lines[0] == "x: mostly unmerged"
    assert "2 merged, 30 closed without merge, 8 open" in lines[1]
    assert lines[-1].strip().startswith("(past outcomes in other repositories")


def test_thresholds_are_the_ones_quoted():
    assert repmod.UNMERGED_MIN_DECIDED == 15 and repmod.UNMERGED_MAX_RATE == 0.15
