"""Optional provider-agnostic LLM review for PRs.

Any OpenAI-compatible chat-completions endpoint. Configured purely through
environment variables - no keys in code, config or logs:

  TRIAGEKIT_LLM_API_KEY   (required to enable)
  TRIAGEKIT_LLM_BASE_URL  (default https://api.openai.com/v1)
  TRIAGEKIT_LLM_MODEL     (default gpt-4o-mini)

The output is advisory: triagekit reports it, it never acts on it.
"""
from __future__ import annotations

import json
import os
import urllib.request

VERDICTS = {"likely-addresses", "unclear", "likely-unrelated"}


def _extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").lstrip()
        if text.lower().startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("no JSON object found in model response")
    return json.loads(text[start:end + 1])


def review_pr(pr_title: str, pr_body: str, issue_context: str, diff: str,
              model: "str | None" = None) -> dict:
    api_key = os.environ.get("TRIAGEKIT_LLM_API_KEY")
    if not api_key:
        raise RuntimeError("TRIAGEKIT_LLM_API_KEY is not set")
    base = os.environ.get("TRIAGEKIT_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = model or os.environ.get("TRIAGEKIT_LLM_MODEL", "gpt-4o-mini")

    prompt = (
        "You are reviewing a pull request for an overloaded open-source maintainer.\n"
        "Decide whether the diff plausibly does what the PR claims. Watch for: "
        "code that references functions or files that do not appear to exist, "
        "placeholder or stub implementations, changes unrelated to the claim, "
        "and copied boilerplate that ignores the project's conventions.\n\n"
        f"PR title: {pr_title}\n\nPR description:\n{pr_body or '(empty)'}\n\n"
        f"Linked issue:\n{issue_context or '(none linked)'}\n\nDiff (possibly truncated):\n{diff or '(unavailable)'}\n\n"
        "Return JSON only, no prose:\n"
        '{"verdict": "likely-addresses" | "unclear" | "likely-unrelated", '
        '"problems": ["specific problem, one per string"], '
        '"summary": "one or two sentences for the maintainer"}'
    )
    req = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps({
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
        }).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
                 "User-Agent": "curl/8"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        payload = json.loads(resp.read().decode())
    data = _extract_json(payload["choices"][0]["message"]["content"])
    verdict = data.get("verdict")
    if verdict not in VERDICTS:
        verdict = "unclear"
    problems = [str(p) for p in data.get("problems", []) if p][:10]
    return {"verdict": verdict, "problems": problems,
            "summary": str(data.get("summary", ""))[:500], "model": model}
