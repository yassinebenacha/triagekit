import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

# Set on GitHub Actions runners (and possibly on a developer's machine). Tests
# that need one set it themselves; none may leak in, or a test run in CI would
# append to the real job summary and switch the output to Actions mode.
_AMBIENT = ("GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY", "GITHUB_EVENT_PATH", "GITHUB_REPOSITORY",
            "GITHUB_API_URL", "GITHUB_TOKEN", "TRIAGEKIT_CONFIG", "TRIAGEKIT_LLM_API_KEY",
            "TRIAGEKIT_LLM_BASE_URL", "TRIAGEKIT_LLM_MODEL")


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch):
    for name in _AMBIENT:
        if name in os.environ:
            monkeypatch.delenv(name)
