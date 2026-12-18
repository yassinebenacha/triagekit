"""Check what a PR or issue refers to against the repository itself.

A report that cites a file the project does not have, a PR that imports a
module nobody wrote, a "Fixes #N" pointing at an issue that does not exist,
a crash "in version 9.9" that was never released: these are facts that can be
checked, and better prose cannot fake them. Every finding quotes the exact
reference and where it was found.

What is checked, against one listing of the repository tree (1 API call):

- paths mentioned in the text (`src/foo/bar.py`), only when the directory they
  name exists in the repository: "my_app/views.py" in an issue is probably the
  reporter's own code and is not reported;
- paths inside a Python package that a traceback shows under site-packages;
- for PRs, imports added by the diff: Python imports of the project's own
  packages (absolute and relative) and JS/TS relative imports (`./x`), resolved
  against the base tree plus the files the PR itself adds;
- for PRs, linked issues (exist? an issue, not a PR? still open?);
- for issues, project versions written next to the project's name
  ("requests 2.99.0"), against the repository's tags.

Limits, reported instead of guessed: a tree GitHub truncates (very large
repositories) means no path or import findings; third-party imports are not
checked; modules generated at build time (`_version`, `*_pb2`) are skipped;
function and class names are not checked.
"""
from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field

from .gh import GitHubError
from .text import one_line, strip_comments

MAX_LINKED_CHECKS = 5
MAX_TAG_PAGES = 3
PY_ROOTS = ("", "src/")
JS_EXTENSIONS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte")
_JS_RESOLVE = ("", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".d.ts", ".json",
               ".vue", ".svelte", ".css", ".scss")
_GENERATED_MODULES = {"_version", "version"}
# A one-segment parent with one of these names exists in most repositories, so
# "src/main.rs" in an issue says nothing about this project: not reported.
_GENERIC_DIRS = {"src", "lib", "app", "apps", "test", "tests", "doc", "docs", "bin", "scripts",
                 "config", "configs", "examples", "example", "build", "dist", "pkg", "cmd",
                 "internal", "packages", "public", "static", "assets", "data", "tools"}
_GENERATED_SUFFIXES = ("_pb2", "_pb2_grpc")

_URL = re.compile(r"[a-z][a-z0-9+.-]*://\S+", re.I)
_PATH = re.compile(r"(?<![\w/.:@-])((?:\.?[\w-][\w.-]*/)+[\w.-]*\w\.[A-Za-z][A-Za-z0-9]{0,7})(?::\d+)?(?![\w/])")
_SITE_PACKAGES = re.compile(r"(?:site|dist)-packages/([\w./-]+?\.py)\b")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_PY_FROM = re.compile(r"^\s*from\s+(\.*)([\w.]*)\s+import\s")
_PY_IMPORT = re.compile(r"^\s*import\s+([\w.]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w.]+(?:\s+as\s+\w+)?)*)\s*(?:#.*)?$")
_JS_IMPORT = re.compile(
    r"""(?:\bfrom\s+|\bimport\s+|\brequire\(\s*|\bimport\(\s*)['"](\.{1,2}/[^'"]+)['"]""")


@dataclass
class Finding:
    kind: str     # missing_path, unresolved_import, linked_issue, unknown_version
    ref: str      # the exact reference that was checked
    detail: str   # what was found, in one sentence
    source: str   # where the reference was found: "PR description", "src/a.py:12", ...

    def to_dict(self) -> dict:
        return {"kind": self.kind, "ref": self.ref, "detail": self.detail, "source": self.source}

    def line(self) -> str:
        return one_line(f"{self.source}: {self.detail}", 300)


@dataclass
class Grounding:
    checked_against: str = ""
    checked: int = 0
    findings: list = field(default_factory=list)
    limitations: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"checked_against": self.checked_against, "checked": self.checked,
                "findings": [f.to_dict() for f in self.findings], "limitations": self.limitations}

    def of_kind(self, *kinds) -> list:
        return [f for f in self.findings if f.kind in kinds]


class RepoTree:
    """The set of paths in a repository at one commit, plus files a PR adds."""

    def __init__(self, files, dirs=(), truncated: bool = False):
        self.files = set(files)
        self.dirs = set(dirs)
        for f in self.files:
            parts = f.split("/")
            for i in range(1, len(parts)):
                self.dirs.add("/".join(parts[:i]))
        self.truncated = truncated
        self._py_local: "set | None" = None

    @classmethod
    def fetch(cls, client, repo: str, ref: str) -> "RepoTree":
        data = client.get(f"/repos/{repo}/git/trees/{ref}", {"recursive": "1"})
        if not isinstance(data, dict) or not isinstance(data.get("tree"), list):
            raise GitHubError(f"unexpected response for the tree of {ref}")
        files = [e["path"] for e in data["tree"] if isinstance(e, dict) and e.get("type") == "blob"]
        dirs = [e["path"] for e in data["tree"] if isinstance(e, dict) and e.get("type") == "tree"]
        return cls(files, dirs, truncated=bool(data.get("truncated")))

    def with_pr_files(self, pr_files: list) -> "RepoTree":
        files = set(self.files)
        for f in pr_files:
            name = f.get("filename")
            if f.get("status") == "removed":
                files.discard(name)
                continue
            if f.get("status") == "renamed" and f.get("previous_filename"):
                files.discard(f["previous_filename"])
            if name:
                files.add(name)
        return RepoTree(files, self.dirs, self.truncated)

    def _suffix(self, path: str, pool) -> bool:
        return path in pool or any(p.endswith("/" + path) for p in pool)

    def has_file(self, path: str) -> bool:
        return self._suffix(path, self.files)

    def has_dir(self, path: str) -> bool:
        return self._suffix(path, self.dirs)


# --- extracting references ---------------------------------------------------

def mentioned_paths(text: str) -> list:
    """Repository-relative-looking paths in prose: URLs, absolute paths and
    domain-like first segments ("github.com/...") are left out."""
    text = _URL.sub(" ", strip_comments(text or ""))
    out = []
    for m in _PATH.finditer(text):
        path = m.group(1)
        first = path.split("/")[0]
        if "." in first.lstrip(".") or path in out:
            continue
        out.append(path)
    return out


def site_package_paths(text: str) -> list:
    """Package-relative paths from tracebacks: .../site-packages/pkg/mod.py -> pkg/mod.py."""
    found = []
    for m in _SITE_PACKAGES.finditer((text or "").replace("\\", "/")):
        if m.group(1) not in found:
            found.append(m.group(1))
    return found


def added_lines(patch: str):
    """(new-file line number, text) for each line a unified diff adds."""
    line = 0
    for raw in (patch or "").splitlines():
        m = _HUNK.match(raw)
        if m:
            line = int(m.group(1))
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            yield line, raw[1:]
            line += 1
        elif raw.startswith("-") or raw.startswith("\\"):
            continue
        else:
            line += 1


# --- checks ------------------------------------------------------------------

def _check_paths(tree: RepoTree, paths: list, source: str, g: Grounding) -> None:
    for path in paths:
        g.checked += 1
        parent = posixpath.dirname(path)
        if tree.has_file(path) or tree.has_dir(path) or not parent or not tree.has_dir(parent):
            continue
        if "/" not in parent and parent.lower() in _GENERIC_DIRS:
            continue
        g.findings.append(Finding("missing_path", path,
                                  f"mentions {path}, which is not in the repository", source))


def _check_site_packages(tree: RepoTree, paths: list, source: str, g: Grounding) -> None:
    for path in paths:
        top = path.split("/")[0]
        if not any(f"{root}{top}/__init__.py" in tree.files for root in PY_ROOTS):
            continue  # another library's file
        g.checked += 1
        if not any(f"{root}{path}" in tree.files for root in PY_ROOTS):
            g.findings.append(Finding("missing_path", path,
                                      f"traceback shows {path}, which is not in the repository", source))


def _local_python_packages(tree: RepoTree) -> set:
    if tree._py_local is not None:
        return tree._py_local
    names: set = set()
    for f in tree.files:
        for root in PY_ROOTS:
            if not f.startswith(root):
                continue
            parts = f[len(root):].split("/")
            if len(parts) == 2 and parts[1] in ("__init__.py", "__init__.pyi"):
                names.add(parts[0])
            elif len(parts) == 1 and parts[0].endswith(".py"):
                names.add(parts[0][:-3])
    tree._py_local = names
    return names


def _python_module_exists(tree: RepoTree, rel: str) -> bool:
    """rel is a slash path relative to a Python root, e.g. "pkg/sub/mod"."""
    name = rel.rsplit("/", 1)[-1]
    if name in _GENERATED_MODULES or name.endswith(_GENERATED_SUFFIXES):
        return True  # generated at build time, usually not committed
    for candidate in (f"{rel}.py", f"{rel}.pyi", f"{rel}/__init__.py", f"{rel}.pyx"):
        if candidate in tree.files:
            return True
    if rel in tree.dirs:
        return True  # package or namespace package
    parent = posixpath.dirname(rel)
    # a compiled extension built from a same-named source (mod.c, mod.cpp, mod.rs)
    return any(posixpath.dirname(f) == parent and posixpath.basename(f).split(".")[0] == name
               for f in tree.files)


def _check_python_imports(tree: RepoTree, filename: str, patch: str, g: Grounding) -> None:
    local = _local_python_packages(tree)
    here = posixpath.dirname(filename)
    for lineno, text in added_lines(patch):
        modules = []
        m = _PY_FROM.match(text)
        if m:
            dots, module = m.group(1), m.group(2)
            if dots:
                if not module:
                    continue  # "from . import x": x may be an attribute of __init__
                base = here
                for _ in range(len(dots) - 1):
                    base = posixpath.dirname(base)
                modules.append((f"{dots}{module}", posixpath.join(base, module.replace(".", "/")), True))
            else:
                modules.append((module, module.replace(".", "/"), False))
        else:
            m = _PY_IMPORT.match(text)
            if m:
                for part in m.group(1).split(","):
                    name = part.strip().split()[0]
                    modules.append((name, name.replace(".", "/"), False))
        for shown, rel, relative in modules:
            if not relative and rel.split("/")[0] not in local:
                continue  # standard library or third-party: not checked
            g.checked += 1
            roots = ("",) if relative else PY_ROOTS
            if any(_python_module_exists(tree, f"{root}{rel}") for root in roots):
                continue
            g.findings.append(Finding("unresolved_import", shown,
                                      f"imports {shown}, which is not a module in the repository or this PR",
                                      f"{filename}:{lineno}"))


def _js_resolves(tree: RepoTree, path: str) -> bool:
    candidates = [path + ext for ext in _JS_RESOLVE]
    candidates += [f"{path}/index{ext}" for ext in _JS_RESOLVE[1:]]
    stem, ext = posixpath.splitext(path)
    if ext in (".js", ".mjs", ".cjs", ".jsx"):  # TypeScript ESM: "./x.js" is x.ts on disk
        candidates += [stem + e for e in (".ts", ".tsx", ".mts", ".cts")]
    return any(c in tree.files for c in candidates)


def _check_js_imports(tree: RepoTree, filename: str, patch: str, g: Grounding) -> None:
    here = posixpath.dirname(filename)
    for lineno, text in added_lines(patch):
        for spec in _JS_IMPORT.findall(text):
            target = posixpath.normpath(posixpath.join(here, spec.split("?")[0].split("#")[0]))
            if target.startswith(".."):
                continue  # outside the repository
            g.checked += 1
            if not _js_resolves(tree, target):
                g.findings.append(Finding("unresolved_import", spec,
                                          f"imports {spec}, which resolves to no file in the repository or this PR",
                                          f"{filename}:{lineno}"))


def check_linked_issues(client, repo: str, numbers: list, g: Grounding) -> dict:
    """Validate linked issues; return {number: issue} for the ones fetched."""
    fetched = {}
    for n in numbers[:MAX_LINKED_CHECKS]:
        g.checked += 1
        try:
            issue = client.get(f"/repos/{repo}/issues/{n}") or {}
        except GitHubError as exc:
            if getattr(exc, "status", None) == 404:
                g.findings.append(Finding("linked_issue", f"#{n}",
                                          f"links #{n}, which does not exist in this repository",
                                          "PR description"))
            else:
                g.limitations.append(one_line(f"could not check linked issue #{n}: {exc}", 200))
            continue
        if not isinstance(issue, dict):
            g.limitations.append(f"could not check linked issue #{n}: unexpected response")
            continue
        fetched[n] = issue
        if "pull_request" in issue:
            g.findings.append(Finding("linked_issue", f"#{n}",
                                      f"links #{n}, which is a pull request, not an issue", "PR description"))
        elif issue.get("state") == "closed":
            g.findings.append(Finding("linked_issue", f"#{n}", f"links #{n}, which is already closed",
                                      "PR description"))
    if len(numbers) > MAX_LINKED_CHECKS:
        g.limitations.append(f"only the first {MAX_LINKED_CHECKS} linked issues were checked")
    return fetched


def _fetch_tree(client, repo: str, ref: "str | None", label: str, g: Grounding) -> "RepoTree | None":
    if not ref:
        g.limitations.append("the commit to check against is unknown; paths and imports were not checked")
        return None
    try:
        tree = RepoTree.fetch(client, repo, ref)
    except GitHubError as exc:
        g.limitations.append(one_line(f"could not read the repository tree, so paths and imports were "
                                      f"not checked: {exc}", 300))
        return None
    if tree.truncated:
        g.limitations.append("the repository tree is too large for one API call (GitHub truncated it), "
                             "so paths and imports were not checked")
        return None
    g.checked_against = label
    return tree


def ground_pr(client, repo: str, pr: dict, files: list, body: str, linked: list) -> "tuple[Grounding, dict]":
    """Check a PR's references. Returns the result and the linked issues fetched."""
    g = Grounding()
    base = pr.get("base") or {}
    tree = _fetch_tree(client, repo, base.get("sha") or base.get("ref"),
                       f"base {base.get('ref') or 'branch'} plus this PR's files", g)
    if tree is not None:
        head = tree.with_pr_files(files)
        _check_paths(head, mentioned_paths(body), "PR description", g)
        for f in files:
            name, patch = f.get("filename") or "", f.get("patch") or ""
            if not patch or f.get("status") == "removed":
                continue
            if name.endswith((".py", ".pyi")):
                _check_python_imports(head, name, patch, g)
            elif name.endswith(JS_EXTENSIONS):
                _check_js_imports(head, name, patch, g)
    fetched = check_linked_issues(client, repo, linked, g)
    return g, fetched


class IssueGrounder:
    """Checks issues of one repository; the tree and tags are fetched once."""

    def __init__(self, client, repo: str):
        self.client, self.repo = client, repo
        self.name = repo.split("/")[1]
        self._version = re.compile(
            rf"(?<![\w.-]){re.escape(self.name)}(?:\s+version|\s*==|\s*@|\s+v|\s)\s*v?(\d+\.\d+(?:\.\d+)?)\b", re.I)
        self._setup = Grounding()
        self._tree: "RepoTree | None" = None
        self._tags: "list | None" = None
        self._tags_problem: "str | None" = None
        self._tags_loaded = False
        self._loaded = False

    def _load_tree(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            meta = self.client.get(f"/repos/{self.repo}") or {}
        except GitHubError as exc:
            self._setup.limitations.append(one_line(f"could not read the repository, so paths were not "
                                                    f"checked: {exc}", 300))
            return
        branch = meta.get("default_branch") if isinstance(meta, dict) else None
        self._tree = _fetch_tree(self.client, self.repo, branch, f"default branch {branch}", self._setup)

    def _tag_names(self, g: Grounding) -> "list | None":
        """Tag names, or None (with the reason added to g) when versions cannot be checked."""
        if not self._tags_loaded:
            self._tags_loaded = True
            names: list = []
            try:
                for page in range(1, MAX_TAG_PAGES + 1):
                    batch = self.client.get(f"/repos/{self.repo}/tags", {"per_page": 100, "page": page}) or []
                    if not isinstance(batch, list):
                        raise GitHubError("unexpected response for the tag list")
                    names += [t.get("name", "") for t in batch if isinstance(t, dict)]
                    if len(batch) < 100:
                        break
                else:
                    self._tags_problem = "the repository has more tags than were listed, so versions were not checked"
            except GitHubError as exc:
                self._tags_problem = one_line(f"could not list tags, so versions were not checked: {exc}", 200)
            if not self._tags_problem and not names:
                self._tags_problem = "the repository has no tags, so versions were not checked"
            self._tags = None if self._tags_problem else names
        if self._tags_problem:
            g.limitations.append(self._tags_problem)
        return self._tags

    @staticmethod
    def _released(version: str, tags: list) -> bool:
        for tag in tags:
            m = re.search(r"(\d+(?:\.\d+)*)\D*$", tag)
            if not m:
                continue
            v = m.group(1)
            if v == version or v.startswith(version + "."):
                return True
        return False

    def check(self, issue: dict) -> Grounding:
        self._load_tree()
        g = Grounding(checked_against=self._setup.checked_against,
                      limitations=list(self._setup.limitations))
        text = f"{issue.get('title') or ''}\n{issue.get('body') or ''}"
        if self._tree is not None:
            _check_paths(self._tree, mentioned_paths(text), "issue", g)
            _check_site_packages(self._tree, site_package_paths(text), "issue traceback", g)
        versions = []
        for v in self._version.findall(strip_comments(text)):
            if v not in versions:
                versions.append(v)
        if versions:
            tags = self._tag_names(g)
            if tags:
                for v in versions:
                    g.checked += 1
                    if not self._released(v, tags):
                        g.findings.append(Finding("unknown_version", v,
                                                  f"mentions {self.name} {v}, which is not a tag in this repository",
                                                  "issue"))
        return g
