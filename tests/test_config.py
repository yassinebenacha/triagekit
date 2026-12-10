import json

from triagekit.config import DEFAULTS, load_config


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


def test_non_bool_flag_keeps_default(tmp_path, capsys):
    p = tmp_path / "triagekit.json"
    p.write_text(json.dumps({"flags": {"no_tests": "false"}}))
    cfg = load_config(str(p))
    assert cfg["flags"]["no_tests"] is True
    assert "must be true or false" in capsys.readouterr().err
