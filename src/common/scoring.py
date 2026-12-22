"""Decision rule and relevance score, shared by S3 (selection), S4, S7 and the comparison."""
from __future__ import annotations

from .config import config, criterion_names


def decide(criteria: dict) -> tuple[str, str]:
    """1. any EC met -> exclude; 2. any IC not_met -> exclude; 3. all IC met -> include;
    4. otherwise unsure. Returns (decision, criterion or reason)."""
    inc, exc = criterion_names()
    for c in exc:
        if criteria[c]["verdict"] == "met":
            return "exclude", c
    for c in inc:
        if criteria[c]["verdict"] == "not_met":
            return "exclude", c
    unclear = [c for c in inc if criteria[c]["verdict"] != "met"]
    return ("include", "") if not unclear else ("unsure", "unclear: " + ", ".join(unclear))


def score(subscores: dict) -> float:
    """Weighted 0-4 subscores scaled to 0-100."""
    w = config()["ranking"]["weights"]
    assert abs(sum(w.values()) - 1) < 1e-9, "ranking.weights must sum to 1"
    return round(sum(w[k] * subscores[k] for k in w) / 4 * 100, 1)
