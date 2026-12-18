"""Per-repo policy configuration.

Config lives in JSON (stdlib-only dependency policy): `triagekit.json` or
`.github/triagekit.json`, an explicit --config path, or the TRIAGEKIT_CONFIG
environment variable. Unknown keys are reported on stderr so typos cannot
silently disable a check.

The CLI commands read the file from the working directory. `triagekit
comment` (the Action) reads it from the repository's default branch through
the API instead (`load_repo_config`): the workspace may not be checked out,
and a pull request must not be able to switch checks off for itself by
editing the config in its own branch.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import sys
from pathlib import Path
from typing import Any

CONFIG_PATHS = ("triagekit.json", ".github/triagekit.json")
MAX_CONFIG_BYTES = 64 * 1024

DEFAULTS: "dict[str, Any]" = {
    "large_diff_threshold": 1000,      # additions+deletions that make a diff "very large"
    "min_body_length": 50,             # PR body shorter than this is "empty/boilerplate"
    "duplicate_threshold": 0.55,       # Jaccard similarity for duplicate issues
    "grounding": True,                 # check paths, imports, links, versions against the repo
    "flags": {                          # per-check on/off for `pr`
        "empty_description": True,
        "empty_diff": True,
        "generic_title": True,
        "large_diff": True,
        "no_linked_issue": True,
        "no_tests": True,
    },
    "llm": {
        "enabled": False,               # --llm overrides on the command line
        "model": None,                  # overrides TRIAGEKIT_LLM_MODEL when set
    },
}

_TOP_KEYS = set(DEFAULTS) - {"flags", "llm"}
_FLAG_KEYS = set(DEFAULTS["flags"])
_LLM_KEYS = set(DEFAULTS["llm"])

# Expected type per scalar key. A JSON typo like "1000" instead of 1000 used to
# reach the comparison and crash with a traceback mid-run, so values are checked
# here and a wrong type keeps the default with a warning.
_SCALAR_TYPES = {
    "large_diff_threshold": (int,),
    "min_body_length": (int,),
    "duplicate_threshold": (int, float),
    "grounding": (bool,),
}


def _warn(msg: str) -> None:
    print(f"triagekit config: {msg}", file=sys.stderr)


def _typed(cfg: dict, key: str, value) -> None:
    """Assign a scalar config value when its type is right, else warn."""
    types = _SCALAR_TYPES[key]
    ok = isinstance(value, types) and not (isinstance(value, bool) and bool not in types)
    if not ok:
        want = " or ".join(t.__name__ for t in types)
        _warn(f"'{key}' must be {want}, got {type(value).__name__}; keeping default {cfg[key]!r}")
        return
    if key == "duplicate_threshold" and not 0 <= value <= 1:
        _warn(f"'duplicate_threshold' must be between 0 and 1, got {value}; keeping default {cfg[key]!r}")
        return
    cfg[key] = value


def defaults() -> dict:
    return json.loads(json.dumps(DEFAULTS))  # deep copy


def parse_config(data, source: str) -> dict:
    """Validate a parsed config file: the defaults, with every valid value applied."""
    cfg = defaults()
    if not isinstance(data, dict):
        _warn(f"{source} must contain a JSON object, got {type(data).__name__}; using defaults")
        return cfg
    for key, value in data.items():
        if key in ("flags", "llm") and not isinstance(value, dict):
            _warn(f"'{key}' must be an object, got {type(value).__name__}; keeping defaults")
        elif key in _TOP_KEYS:
            _typed(cfg, key, value)
        elif key == "flags":
            for fk, fv in value.items():
                if fk not in _FLAG_KEYS:
                    _warn(f"unknown flag '{fk}' ignored")
                elif not isinstance(fv, bool):
                    _warn(f"flag '{fk}' must be true or false, got {type(fv).__name__}; "
                          f"keeping default {cfg['flags'][fk]!r}")
                else:
                    cfg["flags"][fk] = fv
        elif key == "llm":
            for lk, lv in value.items():
                if lk not in _LLM_KEYS:
                    _warn(f"unknown llm key '{lk}' ignored")
                elif lk == "enabled" and not isinstance(lv, bool):
                    _warn(f"llm.enabled must be true or false, got {type(lv).__name__}; "
                          f"keeping default {cfg['llm']['enabled']!r}")
                elif lk == "model" and lv is not None and not isinstance(lv, str):
                    _warn(f"llm.model must be a string, got {type(lv).__name__}; "
                          f"keeping default {cfg['llm']['model']!r}")
                else:
                    cfg["llm"][lk] = lv
        else:
            _warn(f"unknown key '{key}' ignored")
    return cfg


def load_config(path: "str | None" = None) -> dict:
    candidates = []
    if path:
        candidates.append(Path(path))
    elif os.environ.get("TRIAGEKIT_CONFIG"):
        candidates.append(Path(os.environ["TRIAGEKIT_CONFIG"]))
    else:
        candidates = [Path(p) for p in CONFIG_PATHS]
    chosen = next((p for p in candidates if p.is_file()), None)
    if chosen is None:
        if path:  # explicit path must exist
            _warn(f"config file not found: {path}, using defaults")
        return defaults()
    try:
        data = json.loads(chosen.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        _warn(f"could not read {chosen}: {exc}, using defaults")
        return defaults()
    return parse_config(data, str(chosen))


def load_repo_config(client, repo: str) -> "tuple[dict, str | None]":
    """(config, where it came from) from the repository's default branch.

    The contents API without a ref reads the default branch, never a pull
    request's head. The first of CONFIG_PATHS that exists wins; when none
    does, the defaults apply and the source is None. A file that cannot be
    read or parsed keeps the defaults with a warning: the report still runs.
    """
    from .gh import GitHubError

    for path in CONFIG_PATHS:
        source = f"{repo}:{path} (default branch)"
        try:
            meta = client.get(f"/repos/{repo}/contents/{path}")
        except GitHubError as exc:
            if exc.status == 404:
                continue
            _warn(f"could not read {source}: {exc}; using defaults")
            return defaults(), None
        if not isinstance(meta, dict) or meta.get("type") != "file":
            _warn(f"{source} is not a file; ignored")
            continue
        if meta.get("encoding") != "base64" or (meta.get("size") or 0) > MAX_CONFIG_BYTES:
            _warn(f"{source} is larger than {MAX_CONFIG_BYTES // 1024} KiB; using defaults")
            return defaults(), None
        try:
            text = base64.b64decode(meta.get("content") or "").decode("utf-8")
            data = json.loads(text)
        except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
            _warn(f"could not parse {source}: {exc}; using defaults")
            return defaults(), None
        return parse_config(data, source), source
    return defaults(), None
