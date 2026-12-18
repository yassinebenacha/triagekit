import pytest
import json

from triagekit.config import DEFAULTS, load_config, load_repo_config, parse_config


def test_defaults_when_no_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TRIAGEKIT_CONFIG", raising=False)
    cfg = load_config()
    assert cfg == DEFAULTS


def test_file_overrides(tmp_path):
    p = tmp_path / "triagekit.json"
    p.write_text(json.dumps({
        "large_diff_threshold": 300,
        "flags": {"no_tests": False},
        "llm": {"enabled": True, "model": "x"},
    }))
    cfg = load_config(str(p))
    assert cfg["large_diff_threshold"] == 300
    assert cfg["flags"]["no_tests"] is False
    assert cfg["flags"]["large_diff"] is True  # untouched default
    assert cfg["llm"]["enabled"] is True
    assert cfg["llm"]["model"] == "x"


def test_unknown_keys_warn(tmp_path, capsys):
    p = tmp_path / "triagekit.json"
    p.write_text(json.dumps({"nope": 1, "flags": {"alsonope": True}}))
    cfg = load_config(str(p))
    err = capsys.readouterr().err
    assert "unknown key 'nope'" in err
    assert "unknown flag 'alsonope'" in err
    assert cfg == DEFAULTS


def test_missing_explicit_path_warns(tmp_path, capsys):
    cfg = load_config(str(tmp_path / "absent.json"))
    assert cfg == DEFAULTS
    assert "not found" in capsys.readouterr().err


def test_autodetect_dot_github(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TRIAGEKIT_CONFIG", raising=False)
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "triagekit.json").write_text('{"min_body_length": 5}')
    assert load_config()["min_body_length"] == 5


def test_wrong_type_keeps_default_and_warns(tmp_path, capsys):
    p = tmp_path / "triagekit.json"
    p.write_text(json.dumps({"large_diff_threshold": "1000", "min_body_length": None}))
    cfg = load_config(str(p))
    err = capsys.readouterr().err
    assert cfg["large_diff_threshold"] == DEFAULTS["large_diff_threshold"]
    assert cfg["min_body_length"] == DEFAULTS["min_body_length"]
    assert "'large_diff_threshold' must be int" in err


def test_bool_is_not_a_number(tmp_path, capsys):
    p = tmp_path / "triagekit.json"
    p.write_text(json.dumps({"large_diff_threshold": True}))
    cfg = load_config(str(p))
    assert cfg["large_diff_threshold"] == DEFAULTS["large_diff_threshold"]
    assert "must be int" in capsys.readouterr().err


def test_duplicate_threshold_range(tmp_path, capsys):
    p = tmp_path / "triagekit.json"
    p.write_text(json.dumps({"duplicate_threshold": 1.5}))
    cfg = load_config(str(p))
    assert cfg["duplicate_threshold"] == DEFAULTS["duplicate_threshold"]
    assert "between 0 and 1" in capsys.readouterr().err


def test_non_object_file_keeps_defaults(tmp_path, capsys):
    p = tmp_path / "triagekit.json"
    p.write_text("[1, 2]")
    assert load_config(str(p)) == DEFAULTS
    assert "must contain a JSON object" in capsys.readouterr().err


def test_non_object_sections_keep_defaults(tmp_path, capsys):
    p = tmp_path / "triagekit.json"
    p.write_text(json.dumps({"flags": "off", "llm": True}))
    assert load_config(str(p)) == DEFAULTS
    err = capsys.readouterr().err
    assert "'flags' must be an object" in err
    assert "'llm' must be an object" in err


def test_non_bool_flag_keeps_default(tmp_path, capsys):
    p = tmp_path / "triagekit.json"
    p.write_text(json.dumps({"flags": {"no_tests": "false"}}))
    cfg = load_config(str(p))
    assert cfg["flags"]["no_tests"] is True
    assert "must be true or false" in capsys.readouterr().err


# --- the repository's config, read through the API (triagekit comment) ------

import base64  # noqa: E402

from fakes import FakeGitHub  # noqa: E402
from triagekit.gh import GitHubError  # noqa: E402

ROOT_PATH = "/repos/o/r/contents/triagekit.json"
DOTGITHUB_PATH = "/repos/o/r/contents/.github/triagekit.json"


def _file(text: bytes, **kw):
    meta = {"type": "file", "encoding": "base64", "size": len(text),
            "content": base64.encodebytes(text).decode()}  # GitHub wraps base64 at 60 columns
    meta.update(kw)
    return meta


def test_repo_config_from_the_root_file():
    gh = FakeGitHub({("GET", ROOT_PATH): _file(b'{"large_diff_threshold": 99}')})
    cfg, source = load_repo_config(gh, "o/r")
    assert cfg["large_diff_threshold"] == 99 and source == "o/r:triagekit.json (default branch)"
    assert gh.paths() == [ROOT_PATH]  # no ref: the API reads the default branch
    assert gh.calls[0][2] is None


def test_repo_config_falls_back_to_dot_github_then_defaults():
    gh = FakeGitHub({("GET", DOTGITHUB_PATH): _file(b'{"flags": {"no_tests": false}}')})
    cfg, source = load_repo_config(gh, "o/r")
    assert cfg["flags"]["no_tests"] is False and source.startswith("o/r:.github/triagekit.json")
    cfg, source = load_repo_config(FakeGitHub({}), "o/r")
    assert cfg == DEFAULTS and source is None


@pytest.mark.parametrize("route,warning", [
    (_file(b"not json"), "could not parse"),
    (_file(b"\xff\xfe"), "could not parse"),
    (dict(_file(b"{}"), content="!!!"), "could not parse"),
    (_file(b"{}", encoding="none", size=2_000_000), "larger than 64 KiB"),
    (GitHubError("GET x -> HTTP 403: rate limited", status=403), "could not read"),
])
def test_unreadable_repo_config_keeps_defaults_with_a_warning(route, warning, capsys):
    cfg, source = load_repo_config(FakeGitHub({("GET", ROOT_PATH): route}), "o/r")
    assert cfg == DEFAULTS and source is None
    assert warning in capsys.readouterr().err


def test_repo_config_that_is_a_directory_is_skipped(capsys):
    gh = FakeGitHub({("GET", ROOT_PATH): [{"name": "x"}],
                     ("GET", DOTGITHUB_PATH): _file(b'{"min_body_length": 5}')})
    cfg, _ = load_repo_config(gh, "o/r")
    assert cfg["min_body_length"] == 5
    assert "is not a file" in capsys.readouterr().err


def test_repo_config_is_validated_like_a_local_file(capsys):
    cfg, _ = load_repo_config(FakeGitHub({("GET", ROOT_PATH): _file(b'{"grounding": "yes", "nope": 1}')}), "o/r")
    assert cfg["grounding"] is True
    err = capsys.readouterr().err
    assert "'grounding' must be bool" in err and "unknown key 'nope'" in err


def test_parse_config_names_its_source(capsys):
    assert parse_config([1], "o/r:triagekit.json") == DEFAULTS
    assert "o/r:triagekit.json must contain a JSON object" in capsys.readouterr().err
