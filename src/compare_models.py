"""Compare Haiku and Sonnet on every paper both judged (free).

Answers three questions, one per group of papers:
- pilot:        do the models agree? (decide: trust Haiku as the first filter?)
- top:          does Sonnet keep Haiku's top papers? (false positives at the top)
- recall check: does Sonnet include papers Haiku excluded? (false negatives)

Writes data/output/model_comparison.xlsx. Usage: python src/compare_models.py
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common.config import criterion_names, path  # noqa: E402
from common.scoring import decide, score  # noqa: E402
from s04_decide import load_verdicts  # noqa: E402


def groups() -> dict[str, str]:
    g = {}
    for name, f, col in [("pilot", "s03_pilot_selection.csv", None),
                         ("rescreen", "s03_rescreen_selection.csv", "why")]:
        p = path("interim") / f
        if p.exists():
            sel = pd.read_csv(p)
            for _, r in sel.iterrows():
                g.setdefault(r["paper_id"], r[col] if col else name)
    return g


def main() -> None:
    src = load_verdicts()
    haiku, sonnet = src["abstract, Haiku"], src["abstract, Sonnet"]
    both = sorted(set(haiku) & set(sonnet))
    if not both:
        sys.exit("no paper has both a Haiku and a Sonnet verdict yet.")
    meta = pd.read_csv(path("interim") / "s01_cleaned.csv", encoding="utf-8-sig").set_index("paper_id")
    grp = groups()
    inc, exc = criterion_names()

    papers, crit_rows = [], []
    for pid in both:
        h, s = haiku[pid], sonnet[pid]
        dh, rh = decide(h["criteria"])
        ds, rs = decide(s["criteria"])
        papers.append({"paper_id": pid, "group": grp.get(pid, "other"),
                       "Title": meta.loc[pid, "Title"], "haiku": dh, "sonnet": ds,
                       "agree": dh == ds, "haiku_reason": rh, "sonnet_reason": rs,
                       "haiku_score": score(h["subscores"]), "sonnet_score": score(s["subscores"])})
        for c in inc + exc:
            vh, vs = h["criteria"][c], s["criteria"][c]
            if vh["verdict"] != vs["verdict"]:
                crit_rows.append({"paper_id": pid, "criterion": c,
                                  "haiku": vh["verdict"], "haiku_quote": vh["quote"],
                                  "sonnet": vs["verdict"], "sonnet_quote": vs["quote"],
                                  "sonnet_reason": vs["reason"]})
    p = pd.DataFrame(papers)
    c = pd.DataFrame(crit_rows, columns=["paper_id", "criterion", "haiku", "haiku_quote",
                                         "sonnet", "sonnet_quote", "sonnet_reason"])

    summary = []
    for g, sub in p.groupby("group"):
        line = {"group": g, "papers": len(sub), "decisions agree": int(sub["agree"].sum()),
                "score correlation (Spearman)": round(sub["haiku_score"].rank().corr(
                    sub["sonnet_score"].rank()), 2) if len(sub) > 2 else None}
        line |= {f"Haiku {a} -> Sonnet {b}": int(((sub.haiku == a) & (sub.sonnet == b)).sum())
                 for a in ("include", "unsure", "exclude") for b in ("include", "unsure", "exclude")
                 if a != b}
        summary.append(line)
    summary = pd.DataFrame(summary)
    per_crit = (c.groupby("criterion").size().rename("disagreements").reset_index()
                if len(c) else pd.DataFrame(columns=["criterion", "disagreements"]))

    print(summary.T.to_string(header=False))
    print("\ncriterion-level disagreements:\n", per_crit.to_string(index=False))
    rc = p[p["group"].eq("recall check")]
    if len(rc):
        print(f"\nrecall check: Sonnet includes {int((rc.sonnet == 'include').sum())} and marks "
              f"{int((rc.sonnet == 'unsure').sum())} unsure of {len(rc)} papers Haiku excluded.")
    pl = p[p["group"].eq("pilot")]
    if len(pl):
        print(f"\npilot: decisions agree on {int(pl.agree.sum())} of {len(pl)} "
              f"(rule of thumb: about 90% or more -> trust Haiku as the first filter).")

    out = path("output") / "model_comparison.xlsx"
    with pd.ExcelWriter(out) as xw:
        summary.to_excel(xw, sheet_name="Summary", index=False)
        per_crit.to_excel(xw, sheet_name="By criterion", index=False)
        p.sort_values(["group", "agree"]).to_excel(xw, sheet_name="Papers", index=False)
        c.to_excel(xw, sheet_name="Criterion disagreements", index=False)
    print("->", out.relative_to(path("output").parents[1]))


if __name__ == "__main__":
    main()
