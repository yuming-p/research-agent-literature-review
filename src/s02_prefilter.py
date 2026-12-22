"""S2: free pre-filter.

- No 'knowledge'/'learn*' term in title, abstract or author keywords -> exclude
  (fails IC1 by definition).
- No abstract -> unsure (can't be screened from an abstract).
Everything else -> 'screen' (goes to S3).
Usage: python src/s02_prefilter.py
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common.config import path  # noqa: E402

df = pd.read_csv(path("interim") / "s01_cleaned.csv", encoding="utf-8-sig")
text = (df["Title"].fillna("") + " " + df["Abstract"].fillna("") + " "
        + df["Author Keywords"].fillna(""))
has_term = text.str.contains(r"\bknowledge|\blearn", case=False, regex=True)
no_abstract = df["Abstract"].fillna("").str.len() < 50

df["s2_decision"], df["s2_reason"] = "screen", ""
df.loc[~has_term, ["s2_decision", "s2_reason"]] = ["exclude", "S2: no knowledge term"]
df.loc[has_term & no_abstract, ["s2_decision", "s2_reason"]] = ["unsure", "no abstract"]

out = path("interim") / "s02_prefiltered.csv"
df.to_csv(out, index=False, encoding="utf-8-sig")
print(df["s2_decision"].value_counts().to_dict())
print("excluded titles (check these once by eye):")
for t in df.loc[~has_term, "Title"].head(10):
    print("  -", t[:110])
print(f"  ... {(~has_term).sum()} in total, see {out.name} where s2_decision == exclude")
