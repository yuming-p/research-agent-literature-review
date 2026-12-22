"""S9: compare the pipeline with a manual list (free; at the very end).

Input: data/manual/her_list.csv with columns `doi` or `title`, and `decision`
(include/exclude). Reports recall, includes within the top cut-off, precision,
Cohen's kappa, and every disagreement.
Usage: python src/s09_evaluate.py
"""
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common.config import config, path  # noqa: E402


def key(doi, title):
    if isinstance(doi, str) and doi.strip():
        return "doi:" + doi.strip().lower()
    return "t:" + re.sub(r"[^a-z0-9]", "", str(title).lower())


def main() -> None:
    f = path("manual")
    if not f.exists():
        sys.exit(f"no manual list at {f}")
    man = pd.read_csv(f)
    man.columns = [c.lower() for c in man.columns]
    man["k"] = [key(d, t) for d, t in zip(man.get("doi", [None] * len(man)),
                                          man.get("title", [""] * len(man)))]
    man["human"] = man["decision"].str.lower().str.startswith("incl")

    p = pd.read_csv(path("interim") / "s07_ranked.csv", encoding="utf-8-sig")
    p["k"] = [key(d, t) for d, t in zip(p["DOI"], p["Title"])]
    m = man.merge(p, on="k", how="left")
    print(f"matched {m['paper_id'].notna().sum()} of {len(man)} manual records")
    m = m[m["paper_id"].notna()]
    m["pipe"] = m["decision_y"].eq("include")

    tp = (m.human & m.pipe).sum(); fn = (m.human & ~m.pipe).sum()
    fp = (~m.human & m.pipe).sum(); tn = (~m.human & ~m.pipe).sum()
    n = len(m)
    po = (tp + tn) / n
    pe = ((tp + fp) * (tp + fn) + (tn + fn) * (tn + fp)) / n**2
    print(f"recall {tp}/{tp + fn} = {tp / max(tp + fn, 1):.2f}   (matters most)")
    print(f"her includes in top {config()['ranking']['cutoff']}: {(m.human & m.above_cutoff.eq(True)).sum()}")
    print(f"precision {tp}/{tp + fp} = {tp / max(tp + fp, 1):.2f}   kappa {(po - pe) / (1 - pe):.2f}")
    dis = m[m.human != m.pipe][["paper_id", "Title_y", "human", "decision_y", "reason", "quote"]]
    out = path("output") / "s09_disagreements.csv"
    dis.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"{len(dis)} disagreements -> {out.name}")


if __name__ == "__main__":
    main()
