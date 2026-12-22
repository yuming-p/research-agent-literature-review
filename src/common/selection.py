"""Which unsure papers get full-text work first (shared by S5 and S6)."""
from __future__ import annotations

import sys

import pandas as pd

from .config import path


def unsure_by_rank() -> list[str]:
    """Unsure paper_ids in S7's order: tier 1 (judged by both models) first, then by
    score. Full-text effort goes where it can change the top of the list."""
    f = path("interim") / "s07_ranked.csv"
    if not f.exists():
        sys.exit("run `make report` first: full-text stages work through the ranking.")
    r = pd.read_csv(f, encoding="utf-8-sig")
    return list(r[r["decision"].eq("unsure")].sort_values("rank")["paper_id"])
