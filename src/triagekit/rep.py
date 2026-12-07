"""Cross-project contributor reputation from public GitHub data.

This is the signal maintainers asked for: not "how many contributions" but
"what happened to this person's past PRs across every public repo".
All heuristics are transparent: every score comes with its reasons.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone


@dataclass
class Reputation:
    username: str
    account_age_days: int
    public_repos: int
    followers: int
    total_prs: int
    merged_prs: int
    recent_prs_90d: int
    repos_touched: int  # distinct repos among the last 100 PRs
    avg_comments: float = 0.0  # mean comments on the last 100 PRs (review-depth proxy)
    reasons: list[str] = field(default_factory=list)

    @property
    def merge_rate(self) -> float:
        return self.merged_prs / self.total_prs if self.total_prs else 0.0

    @property
    def classification(self) -> str:
        if self.total_prs >= 15 and self.merge_rate < 0.15:
            return "mass-submission pattern"
        if self.recent_prs_90d >= 30 and self.account_age_days < 365:
            return "high-volume new account"
        if self.merged_prs >= 5 and self.merge_rate >= 0.5:
            return "established contributor"
        if self.total_prs == 0:
            return "no PR history"
        return "mixed / insufficient signal"

    def to_dict(self) -> dict:
        return {
            "username": self.username,
            "classification": self.classification,
            "account_age_days": self.account_age_days,
            "public_repos": self.public_repos,
            "followers": self.followers,
            "total_prs": self.total_prs,
            "merged_prs": self.merged_prs,
            "merge_rate": round(self.merge_rate, 3),
            "recent_prs_90d": self.recent_prs_90d,
            "prs_per_week_90d": round(self.recent_prs_90d / 13, 1),
            "repos_touched_last_100_prs": self.repos_touched,
            "avg_comments_last_100_prs": self.avg_comments,
            "reasons": self.reasons,
        }


def build_reputation(client, username: str, *, now: "datetime | None" = None) -> Reputation:
    now = now or datetime.now(timezone.utc)
    user = client.get(f"/users/{username}")
    created = datetime.strptime(user["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    age_days = (now - created).days

    def pr_count(extra: str = "") -> int:
        q = f"type:pr author:{username} {extra}".strip()
        return client.get("/search/issues", {"q": q, "per_page": 1})["total_count"]

    total = pr_count()
    merged = pr_count("is:merged")
    since = (now - timedelta(days=90)).date().isoformat()
    recent = pr_count(f"created:>={since}")

    sample = client.get("/search/issues", {
        "q": f"type:pr author:{username}", "per_page": 100, "sort": "created", "order": "desc",
    }).get("items", [])
    repos = len({item["repository_url"] for item in sample})
    avg_comments = round(sum(item.get("comments", 0) for item in sample) / len(sample), 1) if sample else 0.0

    rep = Reputation(
        username=username,
        account_age_days=age_days,
        public_repos=user.get("public_repos", 0),
        followers=user.get("followers", 0),
        total_prs=total,
        merged_prs=merged,
        recent_prs_90d=recent,
        repos_touched=repos,
        avg_comments=avg_comments,
    )
    if total:
        rep.reasons.append(
            f"{merged}/{total} PRs merged ({rep.merge_rate:.0%}) across {repos} repos in the last 100 PRs"
        )
    if recent:
        rep.reasons.append(f"{recent} PRs opened in the last 90 days")
    rep.reasons.append(f"account age {age_days} days, {rep.public_repos} public repos, {rep.followers} followers")
    if rep.classification == "mass-submission pattern":
        rep.reasons.append("many PRs but almost none merged: classic spray pattern")
    if rep.classification == "established contributor":
        rep.reasons.append("most PRs get merged: history suggests good-faith contributor")
    if sample:
        rep.reasons.append(f"average {avg_comments} comments per PR (review-depth proxy)")
        if recent >= 20 and avg_comments < 1:
            rep.reasons.append("high volume but PRs draw almost no review engagement")
    return rep
