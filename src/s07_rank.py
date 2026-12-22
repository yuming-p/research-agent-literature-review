"""S7: rank included papers by relevance score (free).

score = sum(weight * subscore) / 4 * 100   (subscores 0-4, weights from config.yaml)
Tier first: papers judged by Sonnet (tier 1) rank above Haiku-only papers (tier 2), so
averaged scores are never compared with single-model scores.
Ties: confidence (high first), then number of knowledge families, then year (newer).
Subscores: full text if present; else the mean of Haiku and Sonnet where both judged; else the one there is.
Unsure papers get a score and their own rank, for the "need full text" sheet.
Usage: python src/s07_rank.py
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common.config import config, path  # noqa: E402
from common.scoring import score  # noqa: E402
from s04_decide import load_verdicts  # noqa: E402

CONF = {"high": 0, "medium": 1, "low": 2}


def main() -> None:
    rk = config()["ranking"]
    w = rk["weights"]

    meta = pd.read_csv(path("interim") / "s01_cleaned.csv", encoding="utf-8-sig")
    dec = pd.read_csv(path("interim") / "s04_decisions.csv", encoding="utf-8-sig", dtype=str,
                      keep_default_na=False)
    sources = load_verdicts()
    full, sonnet, haiku = (sources[k] for k in ("full text", "abstract, Sonnet", "abstract, Haiku"))

    rows = []
    for pid in set(full) | set(sonnet) | set(haiku):
        v = full.get(pid) or sonnet.get(pid) or haiku[pid]  # most trusted for labels/reason
        if pid in full:
            s = full[pid]["subscores"]
        elif pid in sonnet and pid in haiku:  # two independent judgements: average them
            s = {k: (sonnet[pid]["subscores"][k] + haiku[pid]["subscores"][k]) / 2 for k in w}
        else:
            s = v["subscores"]
        rows.append({"paper_id": pid,
                     # Tier 1 = judged by Sonnet (or full text): averaged scores are only
                     # compared with each other. Tier 2 = Haiku only, always ranked below.
                     "tier": 1 if (pid in sonnet or pid in full) else 2,
                     "score": score(s),
                     "score_haiku": score(haiku[pid]["subscores"]) if pid in haiku else None,
                     "score_sonnet": score(sonnet[pid]["subscores"]) if pid in sonnet else None,
                     **{f"sub_{k}": s[k] for k in w},
                     "confidence": v["confidence"],
                     "n_families": len(v["knowledge_families"]),
                     "knowledge_families": ", ".join(v["knowledge_families"]),
                     "knowledge_types": ", ".join(v["knowledge_types"]),
                     "is_literature_review_model": v["is_literature_review"],
                     "is_empirical_case": v["is_empirical_case"],
                     "relevance_reason": v["relevance_reason"]})
    scores = pd.DataFrame(rows)

    df = dec.merge(meta[["paper_id", "Title", "Year", "DOI", "Source title", "Document Type",
                         "literature_review"]], on="paper_id").merge(scores, on="paper_id", how="left")
    # S3 confirms the abstract-only "check" review labels
    df.loc[df["literature_review"].eq("check"), "literature_review"] = (
        df["is_literature_review_model"].map({True: "yes", False: ""}))
    df["conf_order"] = df["confidence"].map(CONF)

    order = ["tier", "score", "conf_order", "n_families", "Year"]
    asc = [True, False, True, False, False]
    df["rank"] = pd.NA
    for decision in ("include", "unsure"):
        m = df["decision"].eq(decision) & df["score"].notna()
        ranked = df[m].sort_values(order, ascending=asc)
        df.loc[ranked.index, "rank"] = range(1, len(ranked) + 1)
    df["above_cutoff"] = df["decision"].eq("include") & (df["rank"] <= rk["cutoff"])

    out = path("interim") / "s07_ranked.csv"
    df.drop(columns="conf_order").sort_values(["decision", "rank"]).to_csv(
        out, index=False, encoding="utf-8-sig")

    inc = df[df["decision"].eq("include")]
    t1 = inc[inc["tier"].eq(1)]
    print(f"included {len(inc)} ({len(t1)} judged by both models = tier 1), "
          f"unsure {df['decision'].eq('unsure').sum()}, "
          f"distinct scores among includes: {inc['score'].nunique()}")
    if 0 < len(t1) < rk["cutoff"]:
        print(f"WARNING: only {len(t1)} tier-1 includes, so ranks {len(t1) + 1}-{rk['cutoff']} "
              f"are Haiku-only papers. Consider re-screening more (rescreen.top_n).")
    if len(inc) >= rk["cutoff"]:
        cut = inc[inc["rank"] == rk["cutoff"]].iloc[0]
        cut_score = cut["score"]
        tied = inc[(inc["score"] == cut_score) & (inc["tier"] == cut["tier"])]
        print(f"score at rank {rk['cutoff']}: {cut_score}; {len(tied)} includes share it "
              f"(ranks {int(tied['rank'].min())}-{int(tied['rank'].max())}), split by tiebreakers")
    else:
        print(f"fewer includes than the cut-off ({rk['cutoff']}): look at the unsure list too")
    print("->", out.name)


if __name__ == "__main__":
    main()
