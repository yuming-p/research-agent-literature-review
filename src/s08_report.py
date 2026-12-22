"""S8: write the ranked list as Excel + CSV (free).

Sheets: Ranked (includes), Near miss, Unsure (need full text), Excluded, Run info.
Usage: python src/s08_report.py
"""
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common import usage  # noqa: E402
from common.config import config, path  # noqa: E402


def doi_link(d):
    return f"https://doi.org/{d}" if isinstance(d, str) and d else ""


def main() -> None:
    rk = config()["ranking"]
    df = pd.read_csv(path("interim") / "s07_ranked.csv", encoding="utf-8-sig")
    df["DOI link"] = df["DOI"].map(doi_link)
    subs = [c for c in df.columns if c.startswith("sub_")]
    cols = ["rank", "tier", "score", "above_cutoff", "Title", "Year", "DOI link", "Source title",
            "literature_review", "is_empirical_case", "knowledge_families", "knowledge_types",
            "relevance_reason", *subs, "confidence", "decision_stage", "decision_haiku",
            "decision_sonnet", "score_haiku", "score_sonnet", "flags", "paper_id"]

    inc = df[df["decision"].eq("include")].sort_values("rank")
    sheets = {
        "Ranked": inc[cols],
        "Near miss": inc[(inc["rank"] > rk["cutoff"]) & (inc["rank"] <= rk["near_miss_until"])][cols],
        "Unsure - need full text": df[df["decision"].eq("unsure")].sort_values("rank")[
            ["rank", "score", "reason", *cols[3:]]],
        "Excluded": df[df["decision"].eq("exclude")][
            ["paper_id", "Title", "Year", "DOI link", "decision_stage", "reason", "quote",
             "decision_haiku", "decision_sonnet", "flags"]],
        "Haiku vs Sonnet": df[df["models_agree"].astype(str).eq("False")][
            ["paper_id", "Title", "decision_haiku", "decision_sonnet", "decision", "reason",
             "score_haiku", "score_sonnet", "DOI link"]],
    }
    hashes = sorted({json.loads(l)["prompt_hash"] for f in ("s03_screening.jsonl",
                                                            "s03_rescreen.jsonl")
                     if (path("interim") / f).exists() for l in (path("interim") / f).open()})
    m = config()["models"]
    sheets["Run info"] = pd.DataFrame({"item": [
        "date", "screen / rescreen models", "prompt hash(es)", "full text enabled", "cut-off",
        "weights", "total cost so far (USD)", "papers: include / unsure / exclude / not screened"],
        "value": [date.today().isoformat(), f"{m['screen']['id']} / {m['rescreen']['id']}",
                  ", ".join(hashes),
                  config()["fulltext"]["enabled"], rk["cutoff"], json.dumps(rk["weights"]),
                  round(usage.spent(), 4),
                  " / ".join(str(df["decision"].eq(x).sum())
                             for x in ("include", "unsure", "exclude", "not screened"))]})

    outdir = path("output")
    xlsx = outdir / "ranked_papers.xlsx"
    with pd.ExcelWriter(xlsx) as xw:
        for name, s in sheets.items():
            s.to_excel(xw, sheet_name=name[:31], index=False)
    sheets["Ranked"].to_csv(outdir / "ranked_papers.csv", index=False, encoding="utf-8-sig")
    for name, s in sheets.items():
        print(f"{name}: {len(s)} rows")
    print("->", xlsx.relative_to(outdir.parents[1]))


if __name__ == "__main__":
    main()
