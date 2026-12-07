from datetime import datetime, timezone

from triagekit.rep import build_reputation

NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


class FakeClient:
    def __init__(self, age_days=100, total=40, merged=2, recent=35, repos=25):
        self.counts = {"total": total, "merged": merged, "recent": recent}
        self.repos = repos
        self.age_days = age_days
        self.items = None

    def get(self, path, params=None):
        if path.startswith("/users/"):
            created = "2026-08-28T00:00:00Z" if self.age_days == 100 else "2020-01-01T00:00:00Z"
            return {"created_at": created, "public_repos": 3, "followers": 1}
        q = params["q"]
        if "is:merged" in q:
            return {"total_count": self.counts["merged"]}
        if "created:>=" in q:
            return {"total_count": self.counts["recent"]}
        if params.get("per_page") == 100:
            if self.items is not None:
                return {"items": self.items}
            return {"items": [{"repository_url": f"url{r}"} for r in range(self.repos)]}
        return {"total_count": self.counts["total"]}


def test_mass_submission_pattern():
    rep = build_reputation(FakeClient(), "sprayer", now=NOW)
    assert rep.classification == "mass-submission pattern"
    assert rep.merge_rate == 2 / 40
    assert rep.recent_prs_90d == 35
    assert rep.repos_touched == 25


def test_established_contributor():
    rep = build_reputation(FakeClient(total=20, merged=12, recent=3, repos=4), "dev", now=NOW)
    assert rep.classification == "established contributor"
    assert rep.merge_rate == 0.6


def test_no_history():
    rep = build_reputation(FakeClient(total=0, merged=0, recent=0, repos=0), "newbie", now=NOW)
    assert rep.classification == "no PR history"
    assert rep.merge_rate == 0.0


def test_reasons_are_populated():
    rep = build_reputation(FakeClient(), "x", now=NOW)
    assert rep.reasons and any("merged" in r for r in rep.reasons)


def test_avg_comments_signal():
    c = FakeClient()
    c.items = [{"repository_url": f"url{r}", "comments": r % 3} for r in range(25)]
    rep = build_reputation(c, "x", now=NOW)
    assert rep.avg_comments == round(sum(r % 3 for r in range(25)) / 25, 1)
    assert any("comments per PR" in r for r in rep.reasons)
