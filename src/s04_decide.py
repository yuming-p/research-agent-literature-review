"""S4: apply the decision rule in code (free).

Rule (src/common/scoring.py):
 1. Any exclusion criterion met       -> exclude (that criterion)
 2. Any inclusion criterion not_met   -> exclude (that criterion)
 3. All inclusion criteria met        -> include
 4. Otherwise                         -> unsure (which ICs are unclear)

Which verdict counts, most trusted first: full text (S6) > Sonnet (re-screen) >
Haiku (screen). Haiku's and Sonnet's decisions are both kept for comparison.
Usage: python src/s04_decide.py
"""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common.config import path  # noqa: E402
from common.scoring import decide  # noqa: E402,F401  (re-exported for tests)

SOURCES = [("full text", "s06_fulltext_verdicts.jsonl"),
           ("abstract, Sonnet", "s03_rescreen.jsonl"),
           ("abstract, Haiku", "s03_screening.jsonl")]


def load_jsonl(p: Path) -> dict:
    return {json.loads(l)["paper_id"]: json.loads(l) for l in p.open()} if p.exists() else {}


def load_verdicts() -> dict[str, dict]:
    """{source label: {paper_id: verdict}} for every source that exists."""
    return {label: load_jsonl(path("interim") / f) for label, f in SOURCES}


def main() -> None:
    df = pd.read_csv(path("interim") / "s02_prefiltered.csv", encoding="utf-8-sig")
    sources = load_verdicts()
    haiku, sonnet = sources["abstract, Haiku"], sources["abstract, Sonnet"]

    rows = []
    for r in df.to_dict("records"):
        pid = r["paper_id"]
        out = {"paper_id": pid, "decision": r["s2_decision"], "reason": r["s2_reason"],
               "decision_stage": "prefilter", "quote": "", "flags": "",
               "decision_haiku": decide(haiku[pid]["criteria"])[0] if pid in haiku else "",
               "decision_sonnet": decide(sonnet[pid]["criteria"])[0] if pid in sonnet else ""}
        for label, verdicts in sources.items():  # first (most trusted) source wins
            if pid in verdicts:
                v = verdicts[pid]
                decision, crit = decide(v["criteria"])
                out.update(decision=decision, reason=crit, decision_stage=label,
                           quote=v["criteria"][crit]["quote"] if crit in v["criteria"] else "",
                           flags="; ".join(v.get("flags", [])))
                break
        else:
            if r["s2_decision"] == "screen":
                out.update(decision="not screened", reason="no S3 verdict yet")
        out["models_agree"] = (out["decision_haiku"] == out["decision_sonnet"]
                               if out["decision_sonnet"] else "")
        rows.append(out)

    d = pd.DataFrame(rows)
    out = path("interim") / "s04_decisions.csv"
    d.to_csv(out, index=False, encoding="utf-8-sig")
    print(d["decision"].value_counts().to_dict())
    print("decided by:", d["decision_stage"].value_counts().to_dict())
    ex = d[d["decision"].eq("exclude") & d["decision_stage"].ne("prefilter")]
    print("exclusions by criterion:", ex["reason"].value_counts().to_dict())
    both = d[d["decision_sonnet"].ne("")]
    if len(both):
        print(f"Haiku and Sonnet agree on {both['models_agree'].sum()} of {len(both)} "
              f"(see `make compare`)")
    print("->", out.name)


if __name__ == "__main__":
    main()
