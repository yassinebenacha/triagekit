from triagekit.cli import main


def test_version(capsys):
    try:
        main(["--version"])
    except SystemExit as e:
        assert e.code == 0
    assert "triagekit" in capsys.readouterr().out


def test_issues_json(monkeypatch, capsys):
    import triagekit.cli as cli

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def get(self, path, params=None):
            return [{"number": 1, "title": "Bug with steps to reproduce and version 1.2",
                     "body": "steps to reproduce ... version 1.2 ``` log ```", "comments": 0,
                     "author_association": "NONE", "html_url": "u"}]

    monkeypatch.setattr(cli, "GitHubClient", FakeClient)
    rc = main(["issues", "--repo", "o/r", "--json"])
    assert rc == 0
    import json
    data = json.loads(capsys.readouterr().out)
    assert data[0]["number"] == 1
    assert data[0]["score"] > 0
