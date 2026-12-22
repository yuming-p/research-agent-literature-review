import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from common import config as cfg  # noqa: E402


@pytest.fixture
def tmp_root(tmp_path, monkeypatch):
    """Redirect cache/usage paths to a temp dir; config and criteria still load from the repo."""
    monkeypatch.setattr(cfg, "DATA_ROOT", tmp_path)
    return tmp_path


def make_verdict(**overrides):
    inc, exc = cfg.criterion_names()
    v = {"criteria": {c: {"verdict": "met", "quote": "knowledge", "reason": "r"} for c in inc}
         | {c: {"verdict": "not_met", "quote": "", "reason": ""} for c in exc},
         "knowledge_families": ["sharing"], "knowledge_types": [], "is_literature_review": False,
         "is_empirical_case": True, "subscores": {s: 2 for s in cfg.subscore_names()},
         "relevance_reason": "r", "confidence": "high"}
    for k, val in overrides.items():
        v["criteria"][k]["verdict"] = val
    return v
