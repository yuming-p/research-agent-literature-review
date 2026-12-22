"""Build a workbook for a human to check the model (free).

Papers: the top 90, the near-miss ranks 91-130, and a random sample of papers the
model excluded, shuffled together so the reviewer can't tell the groups apart.

data/output/review_sheet.xlsx
  Review           blind: title, abstract, DOI + columns to fill in. Judge here first.
  Model reasoning  the deciding verdict per criterion (verdict, quote, reason).
                   Open it only after judging a paper, to fill in wrong_criterion.
  Instructions
data/interim/review_key.csv   which group each paper is in (read by evaluate_review.py)

Never overwrites a sheet that exists (it may hold someone's work); --force to rebuild.
Usage: python src/review_sheet.py [--force]
"""
import argparse
import sys
from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Font
from openpyxl.worksheet.datavalidation import DataValidation

sys.path.insert(0, str(Path(__file__).parent))
from common.config import config, criterion_names, path  # noqa: E402
from s04_decide import load_verdicts  # noqa: E402

HUMAN_COLS = ["human_decision", "wrong_criterion", "note"]
INSTRUCTIONS = """How to review
1. In 'Review', read each title and abstract and fill in human_decision: include or exclude,
   by the criteria in criteria.yaml. Use 'unsure' only if the abstract truly can't tell.
2. Only after deciding, look the paper up in 'Model reasoning' (same review_id). If the model
   got a criterion wrong, put its name in wrong_criterion (e.g. IC3_multistakeholder) and say
   why in note.
3. Don't reorder or delete rows; adding notes is fine. Save, then run `make evaluate-review`.
The rows mix papers the model included and excluded, in random order, on purpose."""


def build_key() -> pd.DataFrame:
    rk, rv = config()["ranking"], config()["review"]
    r = pd.read_csv(path("interim") / "s07_ranked.csv", encoding="utf-8-sig")
    inc = r[r["decision"].eq("include")]
    top = inc[inc["rank"] <= rk["cutoff"]].assign(group="top 90")
    near = inc[(inc["rank"] > rk["cutoff"]) & (inc["rank"] <= rk["near_miss_until"])].assign(
        group=f"near miss {rk['cutoff'] + 1}-{rk['near_miss_until']}")
    exc = r[r["decision"].eq("exclude") & r["decision_stage"].ne("prefilter")]
    sample = exc.sample(min(len(exc), rv["excluded_sample"]), random_state=rv["seed"]).assign(
        group="excluded sample")
    key = pd.concat([top, near, sample]).sample(frac=1, random_state=rv["seed"])  # shuffle
    key["review_id"] = [f"R{i:03d}" for i in range(1, len(key) + 1)]
    return key[["review_id", "paper_id", "group", "decision", "rank", "score",
                "decision_stage", "reason"]].rename(
        columns={"decision": "model_decision", "rank": "model_rank", "score": "model_score",
                 "reason": "model_reason"})


def reasoning_rows(key: pd.DataFrame, titles: pd.Series) -> pd.DataFrame:
    src = load_verdicts()  # full text > Sonnet > Haiku: the verdict that decided
    inc, exc = criterion_names()
    rows = []
    for k in key.to_dict("records"):
        label, v = next((lab, s[k["paper_id"]]) for lab, s in src.items() if k["paper_id"] in s)
        row = {"review_id": k["review_id"], "paper_id": k["paper_id"],
               "Title": titles[k["paper_id"]],
               "model_decision": k["model_decision"], "decided_by": label,
               "decided_on": k["model_reason"] or "all inclusion criteria met",
               "relevance_reason": v["relevance_reason"], "confidence": v["confidence"]}
        for c in inc + exc:
            x = v["criteria"][c]
            row[f"{c} verdict"] = x["verdict"]
            row[f"{c} quote"] = x["quote"]
            row[f"{c} reason"] = x["reason"]
        row.update({f"sub_{s}": n for s, n in v["subscores"].items()})
        rows.append(row)
    return pd.DataFrame(rows)


def format_sheets(xw, review_len: int) -> None:
    ws = xw.sheets["Review"]
    widths = {"A": 9, "B": 8, "C": 50, "D": 6, "E": 90, "F": 28, "G": 16, "H": 22, "I": 40}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "C2"
    dv = DataValidation(type="list", formula1='"include,exclude,unsure"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"G2:G{review_len + 1}")
    inc, exc = criterion_names()
    dv2 = DataValidation(type="list", formula1='"' + ",".join(inc + exc) + '"', allow_blank=True)
    ws.add_data_validation(dv2)
    dv2.add(f"H2:H{review_len + 1}")
    ws2 = xw.sheets["Model reasoning"]
    ws2.freeze_panes = "D2"  # review_id, paper_id and Title stay visible while scrolling right
    for row in ws2.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for col in ws2.iter_cols(min_row=1, max_row=1):
        ws2.column_dimensions[col[0].column_letter].width = 30
    ws2.column_dimensions["A"].width = 9
    ws2.column_dimensions["B"].width = 8
    ws2.column_dimensions["C"].width = 50
    for name in ("Review", "Model reasoning"):
        for cell in xw.sheets[name][1]:
            cell.font = Font(bold=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="rebuild even if a sheet exists")
    a = ap.parse_args()
    out = path("output") / "review_sheet.xlsx"
    if out.exists() and not a.force:
        sys.exit(f"{out.name} exists and may contain someone's review; use --force to rebuild "
                 f"(back it up first).")

    key = build_key()
    meta = pd.read_csv(path("interim") / "s01_cleaned.csv", encoding="utf-8-sig").set_index("paper_id")
    review = pd.DataFrame({
        "review_id": key["review_id"], "paper_id": key["paper_id"],
        "Title": key["paper_id"].map(meta["Title"]), "Year": key["paper_id"].map(meta["Year"]),
        "Abstract": key["paper_id"].map(meta["Abstract"]),
        "DOI link": key["paper_id"].map(meta["DOI"]).map(
            lambda d: f"https://doi.org/{d}" if isinstance(d, str) else ""),
        **{c: "" for c in HUMAN_COLS}})

    with pd.ExcelWriter(out, engine="openpyxl") as xw:
        review.to_excel(xw, sheet_name="Review", index=False)
        reasoning_rows(key, meta["Title"]).to_excel(xw, sheet_name="Model reasoning", index=False)
        pd.DataFrame({"Instructions": INSTRUCTIONS.splitlines()}).to_excel(
            xw, sheet_name="Instructions", index=False)
        format_sheets(xw, len(review))
    key.to_csv(path("interim") / "review_key.csv", index=False)
    print(key["group"].value_counts().to_dict(), f"-> {out.relative_to(out.parents[2])}")


if __name__ == "__main__":
    main()
