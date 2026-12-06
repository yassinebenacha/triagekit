import pytest

from triagekit.llm import VERDICTS, _extract_json


def test_extract_json_variants():
    assert _extract_json('{"verdict": "unclear"}')["verdict"] == "unclear"
    assert _extract_json('```json\n{"verdict": "unclear"}\n```')["verdict"] == "unclear"
    with pytest.raises(ValueError):
        _extract_json("not json")


def test_verdicts_set():
    assert "unclear" in VERDICTS and len(VERDICTS) == 3
