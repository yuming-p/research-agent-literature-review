"""Score the model against a filled-in review sheet (free).

Reads data/output/review_sheet.xlsx (sheet 'Review') and data/interim/review_key.csv.
Reports, per group:
- top 90:           precision = share the reviewer would include
- near miss:        share the reviewer would include (is the cut-off in the right place?)
- excluded sample:  miss rate = share the reviewer would include (recall problem)
plus which criteria the reviewer flagged as wrong, and every disagreement.
Works on a partly filled sheet: only rows with a human_decision count.
Usage: python src/evaluate_review.py
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common.config import path  # noqa: E402


def main() -> None:
    sheet = path("output") / "review_sheet.xlsx"
    key_file = path("interim") / "review_key.csv"
    if not (sheet.exists() and key_file.exists()):
        sys.exit("no review sheet yet: run `make review` and fill it in.")
    rev = pd.read_excel(sheet, sheet_name="Review")
    d = rev.merge(pd.read_csv(key_file), on=["review_id", "paper_id"])
    d["human"] = d["human_decision"].astype(str).str.strip().str.lower()
    done = d[d["human"].isin(["include", "exclude", "unsure"])]
    print(f"reviewed {len(done)} of {len(d)} papers\n")
    if done.empty:
        return

    for group, g in done.groupby("group"):
        n, inc = len(g), (g["human"] == "include").sum()
        uns = (g["human"] == "unsure").sum()
        if group == "excluded sample":
            what = f"miss rate: reviewer would include {inc} of {n} model exclusions"
        else:
            what = f"precision: reviewer would include {inc} of {n}"
        print(f"{group:22s} {what} ({inc / n:.0%}); unsure {uns}")

    wrong = done["wrong_criterion"].dropna().astype(str).str.strip()
    wrong = wrong[wrong.ne("")]
    if len(wrong):
        print("\ncriteria the reviewer says the model got wrong:")
        print(wrong.value_counts().to_string())

    model_inc = done["model_decision"].eq("include")
    dis = done[(model_inc & done["human"].eq("exclude")) | (~model_inc & done["human"].eq("include"))]
    out = path("output") / "review_disagreements.csv"
    dis[["review_id", "paper_id", "group", "model_decision", "model_rank", "decision_stage",
         "model_reason", "human", "wrong_criterion", "note", "Title"]].to_csv(
        out, index=False, encoding="utf-8-sig")
    print(f"\n{len(dis)} disagreements -> {out.relative_to(out.parents[2])}")


if __name__ == "__main__":
    main()
