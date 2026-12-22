"""S1: clean the Scopus export (free).

Removes excluded document types, de-duplicates, labels literature reviews and
assigns stable paper_ids. Usage: python src/s01_clean.py
"""
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common.config import criteria, path  # noqa: E402

src, out = path("raw"), path("interim") / "s01_cleaned.csv"
df = pd.read_csv(src, sep=";", encoding="utf-8-sig")
df = df.drop(columns=[c for c in df.columns if c.startswith("Unnamed")])
n0 = len(df)

drop_types = criteria()["excluded_document_types"]
removed_type = df["Document Type"].isin(drop_types)
print("removed by type:", df.loc[removed_type, "Document Type"].value_counts().to_dict())
df = df[~removed_type].copy()


def norm(t):
    return re.sub(r"[^a-z0-9]", "", str(t).lower())


df["abs_len"] = df["Abstract"].fillna("").str.len()
df = df.sort_values("abs_len", ascending=False)  # keep the copy with the fullest abstract
df["doi_n"] = df["DOI"].str.lower().str.strip()
before = len(df)
df = df[~(df["doi_n"].notna() & df.duplicated("doi_n"))]
df = df[~df["Title"].map(norm).duplicated()]
print("duplicates removed:", before - len(df))

# Literature review label: yes (Scopus type or title) / check (abstract only; S3 confirms)
title_pat = (r"\b(?:literature review|systematic review|scoping review|integrative review|"
             r"review of (?:the )?literature|meta-analysis|bibliometric|state of the art|"
             r"state-of-the-art review)\b")
abs_pat = (r"\b(?:systematic|scoping|integrative|bibliometric) (?:literature )?review\b|"
           r"\bthis (?:literature )?review\b")
title_rev = df["Title"].str.contains(title_pat, case=False, regex=True, na=False)
abs_rev = df["Abstract"].str.contains(abs_pat, case=False, regex=True, na=False)
df["lit_review_basis"] = ""
df.loc[abs_rev, "lit_review_basis"] = "abstract"
df.loc[title_rev, "lit_review_basis"] = "title"
df.loc[df["Document Type"].eq("Review"), "lit_review_basis"] = "Scopus type"
df["literature_review"] = df["lit_review_basis"].map(
    {"Scopus type": "yes", "title": "yes", "abstract": "check"}).fillna("")
df.loc[df["Document Type"].eq("Conference review"), ["literature_review", "lit_review_basis"]] = ""

df = df.sort_values(["Year", "Title"]).drop(columns=["abs_len", "doi_n"])
df.insert(0, "paper_id", [f"P{i:04d}" for i in range(1, len(df) + 1)])
df.to_csv(out, index=False, encoding="utf-8-sig")

print("kept:", len(df), "of", n0)
print(df["Document Type"].value_counts().to_dict())
print("literature reviews:", df["literature_review"].value_counts().to_dict())
print("no abstract:", (df["Abstract"].fillna("").str.len() < 50).sum())
print("->", out.relative_to(path("interim").parents[1]))
