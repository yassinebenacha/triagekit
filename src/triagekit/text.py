"""Handling of untrusted text: PR titles and bodies, issue text, model output.

Everything that came from someone other than the maintainer goes through these
helpers before triagekit prints or posts it.
"""
from __future__ import annotations

import re

_WS = re.compile(r"\s+")
# Control characters, zero-width characters and bidirectional overrides
# ("Trojan Source"): invisible in a comment but able to reorder or hide text.
_INVISIBLE = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u2028\u2029\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]"
)


_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
_NO_RESPONSE = re.compile(r"^\s*_No response_\s*$", re.I)  # GitHub issue forms: empty field
_TASK = re.compile(r"^\s*[-*+]\s+\[[ xX]\]\s")                # checklist line, ticked or not
_HEADING = re.compile(r"^\s{0,3}(?:#{1,6}\s+\S.*|\*\*[^*\n]+\*\*:?)\s*$")  # "### Steps" or "**Steps**"
# A label with nothing after it ("- OS:", "Steps to reproduce:") is treated like
# a heading: kept when content follows, dropped when the field was left empty.
# A placeholder such as "- Browser [e.g. chrome, safari]" is always template text.
_LABEL = re.compile(r"^\s*[-*]?\s*[^:\n\[\]]{1,40}:\s*$")
_PLACEHOLDER = re.compile(r"^\s*[-*]?\s*[^\n\[\]]{0,40}[\[(]e\.?\s?g\.?[^\])\n]*[\])]\s*$", re.I)
# Instruction lines of GitHub's built-in default issue templates, which many
# repositories use unchanged and which reporters often leave in place.
_DEFAULT_TEMPLATE_LINES = frozenset(s.lower() for s in (
    "A clear and concise description of what the bug is.",
    "Steps to reproduce the behavior:",
    "1. Go to '...'",
    "2. Click on '....'",
    "3. Scroll down to '....'",
    "4. See error",
    "A clear and concise description of what you expected to happen.",
    "If applicable, add screenshots to help explain your problem.",
    "Add any other context about the problem here.",
    "A clear and concise description of what the problem is. Ex. I'm always frustrated when [...]",
    "A clear and concise description of what you want to happen.",
    "A clear and concise description of any alternative solutions or features you've considered.",
    "Add any other context or screenshots about the feature request here.",
))


def _is_boilerplate(line: str) -> bool:
    return bool(_NO_RESPONSE.match(line) or _TASK.match(line) or _PLACEHOLDER.match(line)
                or line.strip().lower() in _DEFAULT_TEMPLATE_LINES)


def strip_comments(text) -> str:
    """Remove HTML comments, where templates keep their instructions."""
    return _HTML_COMMENT.sub("", text or "")


def clean_body(text) -> str:
    """What the author actually wrote, without the template around it.

    Removes HTML comments, the `_No response_` GitHub writes for an empty
    issue-form field, checklist lines, fields left at their default ("- OS:",
    "[e.g. iOS]"), the instruction lines of GitHub's default issue templates,
    and headings whose section is then empty. A heading followed by real
    content is kept, so "### Steps to reproduce" still counts when steps follow
    it, but not when the section was left blank.
    """
    out: list = []
    pending: "str | None" = None
    for line in strip_comments(text).splitlines():
        if _is_boilerplate(line):
            continue
        if _HEADING.match(line) or _LABEL.match(line):
            pending = line  # an earlier heading with no content under it is dropped
            continue
        if not line.strip():
            if out and out[-1] != "":
                out.append("")
            continue
        if pending is not None:
            out.append(pending)
            pending = None
        out.append(line)
    return "\n".join(out).strip()


def without_headings(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not _HEADING.match(line))


def one_line(text, max_len: int = 300) -> str:
    """Collapse untrusted text to a single printable line of at most max_len chars.

    A single line cannot open or close a Markdown code fence, start a heading or
    a list, or begin a GitHub Actions workflow command, so it is safe to print
    after a prefix inside a report.
    """
    s = _INVISIBLE.sub("", "" if text is None else str(text))
    s = _WS.sub(" ", s).strip()
    if len(s) > max_len:
        s = s[: max(0, max_len - 3)].rstrip() + "..."
    return s
