"""Cross-project contributor reputation from public GitHub data.

This is the signal maintainers asked for: not "how many contributions" but
"what happened to this person's past PRs in other people's repositories".

Fairness rules, because this lands in a public comment on someone's PR:

- Only decided PRs count toward the merge rate (merged / (merged + closed
  without merge)). A PR still waiting for review is not a rejection.
- PRs to repositories the user owns are excluded: merging your own PRs says
  nothing about how others received your work, and it would be trivial to game.
- Bot accounts are reported as automated, not scored.
- Classifications describe outcomes ("mostly unmerged"), never intent, and
  every one comes with the numbers and threshold behind it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

# Thresholds, named so the reasons can quote them.
UNMERGED_MIN_DECIDED = 15
UNMERGED_MAX_RATE = 0.15
VOLUME_MIN_RECENT = 30
VOLUME_MAX_AGE_DAYS = 365
MERGED_MIN = 5
MERGED_MIN_RATE = 0.5

AUTOMATED = "automated account"
NO_HISTORY = "no PR history"
MOSTLY_UNMERGED = "mostly unmerged"
HIGH_RECENT_VOLUME = "high recent volume"
MOSTLY_MERGED = "mostly merged"
MIXED = "mixed / insufficient signal"


@dataclass
class Reputation:
    username: str
    account_age_days: int
    public_repos: int
    followers: int
    total_prs: int
    merged_prs: int
    recent_prs_90d: int
    repos_touched: int  # distinct repos among the sampled recent PRs
    avg_comments: float = 0.0  # mean comments on the sampled PRs (review-depth proxy)
    closed_unmerged_prs: int = 0
    sample_size: int = 0
    account_type: str = "User"
    search_incomplete: bool = False
    reasons: list[str] = field(default_factory=list)

    @property
    def open_prs(self) -> int:
        return max(0, self.total_prs - self.merged_prs - self.closed_unmerged_prs)

    @property
    def decided_prs(self) -> int:
        return self.merged_prs + self.closed_unmerged_prs

    @property
    def merge_rate(self) -> float:
        return self.merged_prs / self.decided_prs if self.decided_prs else 0.0

    @property
    def classification(self) -> str:
        if self.account_type == "Bot":
            return AUTOMATED
        if self.total_prs == 0:
            return NO_HISTORY
        if self.decided_prs >= UNMERGED_MIN_DECIDED and self.merge_rate < UNMERGED_MAX_RATE:
            return MOSTLY_UNMERGED
        if self.recent_prs_90d >= VOLUME_MIN_RECENT and self.account_age_days < VOLUME_MAX_AGE_DAYS:
            return HIGH_RECENT_VOLUME
        if self.merged_prs >= MERGED_MIN and self.merge_rate >= MERGED_MIN_RATE:
            return MOSTLY_MERGED
        return MIXED

    def to_dict(self) -> dict:
        return {
            "username": self.username,
            "classification": self.classification,
            "account_type": self.account_type,
            "account_age_days": self.account_age_days,
            "public_repos": self.public_repos,
            "followers": self.followers,
            "own_repos_excluded": True,
            "total_prs": self.total_prs,
            "merged_prs": self.merged_prs,
            "closed_unmerged_prs": self.closed_unmerged_prs,
            "open_prs": self.open_prs,
            "decided_prs": self.decided_prs,
            "merge_rate": round(self.merge_rate, 3),
            "recent_prs_90d": self.recent_prs_90d,
            "prs_per_week_90d": round(self.recent_prs_90d / 13, 1),
            "sample_size": self.sample_size,
            "repos_touched_last_100_prs": self.repos_touched,
            "avg_comments_last_100_prs": self.avg_comments,
            "search_incomplete": self.search_incomplete,
            "reasons": self.reasons,
        }


def _explain(rep: Reputation) -> str:
    c = rep.classification
    rate = f"{rep.merged_prs} of {rep.decided_prs} decided PRs merged ({rep.merge_rate:.0%})"
    if c == NO_HISTORY:
        return "no pull requests found in repositories this user does not own"
    if c == MOSTLY_UNMERGED:
        return (f"{rate}: below {UNMERGED_MAX_RATE:.0%} with at least "
                f"{UNMERGED_MIN_DECIDED} decided PRs")
    if c == HIGH_RECENT_VOLUME:
        return (f"{rep.recent_prs_90d} PRs opened in the last 90 days (at least {VOLUME_MIN_RECENT}) "
                f"on an account {rep.account_age_days} days old (under {VOLUME_MAX_AGE_DAYS})")
    if c == MOSTLY_MERGED:
        return f"{rate}: at least {MERGED_MIN} merged and {MERGED_MIN_RATE:.0%} or more"
    if rep.decided_prs:
        return f"{rate}; no threshold reached"
    return "no decided PRs yet; no threshold reached"


def build_reputation(client, username: str, *, now: "datetime | None" = None) -> Reputation:
    now = now or datetime.now(timezone.utc)
    user = client.get(f"/users/{username}")
    created = datetime.strptime(user["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    age_days = (now - created).days
    common = dict(username=username, account_age_days=age_days,
                  public_repos=user.get("public_repos", 0), followers=user.get("followers", 0))

    if user.get("type") == "Bot":
        rep = Reputation(**common, total_prs=0, merged_prs=0, recent_prs_90d=0, repos_touched=0,
                         account_type="Bot")
        rep.reasons.append("bot account: reputation is not computed")
        return rep

    base = f"type:pr author:{username} -user:{username}"
    incomplete = False

    def search(q: str, per_page: int = 1, **extra) -> dict:
        nonlocal incomplete
        result = client.get("/search/issues", {"q": q, "per_page": per_page, **extra}) or {}
        incomplete = incomplete or bool(result.get("incomplete_results"))
        return result

    sample = search(base, per_page=100, sort="created", order="desc")
    items = sample.get("items") or []
    total = sample.get("total_count", len(items))
    merged = search(f"{base} is:merged").get("total_count", 0) if total else 0
    closed_unmerged = search(f"{base} is:closed is:unmerged").get("total_count", 0) if total else 0
    since = (now - timedelta(days=90)).date().isoformat()
    recent = search(f"{base} created:>={since}").get("total_count", 0) if total else 0

    repos = len({item.get("repository_url") for item in items})
    avg_comments = round(sum(item.get("comments", 0) for item in items) / len(items), 1) if items else 0.0

    rep = Reputation(
        **common,
        total_prs=total,
        merged_prs=merged,
        closed_unmerged_prs=closed_unmerged,
        recent_prs_90d=recent,
        repos_touched=repos,
        avg_comments=avg_comments,
        sample_size=len(items),
        search_incomplete=incomplete,
    )
    rep.reasons.append(_explain(rep))
    rep.reasons.append("PRs to repositories the user owns are not counted; open PRs do not count "
                       "against the merge rate")
    if incomplete:
        rep.reasons.append("GitHub search reported incomplete results, so counts may be low")
    return rep
