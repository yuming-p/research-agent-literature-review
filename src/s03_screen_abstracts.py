"""S3: abstract screening with the Anthropic client SDK (paid, cheap).

Two roles, same prompt and schema:
- screen   (Haiku 5.5): every paper that passed S2.
- rescreen (Sonnet 5.5): the top N included papers from the Haiku ranking, judged
  again independently. The selection is frozen on first use, so re-ranking after
  the re-screen never changes which papers were re-screened.

Why the client SDK here and not the Agent SDK: every paper gets the same
question, so one plain Messages call per paper is all that's needed. The Agent
SDK would add Claude Code's system prompt and tool loop to each call.

Cost levers used:
- Message Batches API (50% off) for full runs.
- Prompt caching: the long criteria prompt is the same for every paper.
- Structured outputs: the API guarantees the JSON shape, so no retries for bad JSON.
- Thinking disabled + low effort on Haiku: no hidden reasoning tokens.
- Cache on disk: a rerun with unchanged prompt/criteria/model costs nothing.

Usage:
  python src/s03_screen_abstracts.py --dry-run            # show prompt + cost estimate, no call
  python src/s03_screen_abstracts.py --limit 30           # pilot: synchronous, stratified sample
  python src/s03_screen_abstracts.py --ids P0012,P0450    # specific papers, synchronous
  python src/s03_screen_abstracts.py --batch              # submit all remaining papers as a batch
  python src/s03_screen_abstracts.py --batch              # run again later: collects the results
  python src/s03_screen_abstracts.py --rescreen --batch   # Sonnet on the top N (after S7)
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common import cache, usage  # noqa: E402
from common.config import config, criteria, path  # noqa: E402
from common.prompt import paper_message, prompt_hash, render  # noqa: E402
from common.quotes import enforce  # noqa: E402
from common.schemas import validate, verdict_schema  # noqa: E402
from common.scoring import decide, score  # noqa: E402

# role -> (cache/usage stage name, output file)
ROLES = {"screen": ("s03", "s03_screening.jsonl"),
         "rescreen": ("s03_rescreen", "s03_rescreen.jsonl")}


# ---------------------------------------------------------------- request building
def setup(role: str = "screen") -> tuple[str, dict, dict, str]:
    m = config()["models"][role]
    system = render("screen_abstract.md")
    schema = verdict_schema()
    settings = {k: m[k] for k in ("id", "max_tokens", "thinking", "effort")}
    return system, schema, settings, prompt_hash(system, schema, settings)


def request_params(row: dict, system: str, schema: dict, settings: dict, ttl: str) -> dict:
    """One Messages API request. The same dict is used for sync calls and batch entries."""
    return {
        "model": settings["id"],
        "max_tokens": settings["max_tokens"],
        # The system prompt is identical for every paper -> mark it cacheable.
        "system": [{"type": "text", "text": system,
                    "cache_control": {"type": "ephemeral", "ttl": ttl}}],
        "messages": [{"role": "user", "content": paper_message(row)}],
        "thinking": settings["thinking"],
        "output_config": {"effort": settings["effort"],
                          "format": {"type": "json_schema", "schema": schema}},
    }


# ---------------------------------------------------------------- response handling
def handle(msg, paper_id: str, settings: dict, phash: str, batch: bool, ttl: str,
           stage: str = "s03") -> bool:
    """Log the cost of one response (always: it was billed) and cache it if usable."""
    u = msg.usage
    usage.log(stage, paper_id, settings["id"], batch=batch, input_tokens=u.input_tokens,
              output_tokens=u.output_tokens,
              cache_write_tokens=u.cache_creation_input_tokens or 0,
              cache_read_tokens=u.cache_read_input_tokens or 0, cache_ttl=ttl)
    if msg.stop_reason != "end_turn":  # e.g. max_tokens, schema_enforcement_failed, refusal
        print(f"  {paper_id}: unusable response, stop_reason={msg.stop_reason}")
        return False
    text = "".join(b.text for b in msg.content if b.type == "text")
    verdict = json.loads(text)
    if errs := validate(verdict):
        print(f"  {paper_id}: invalid verdict {errs}")
        return False
    cache.put(stage, paper_id, phash, settings["id"], {
        "paper_id": paper_id, "model": settings["id"], "prompt_hash": phash,
        "settings": settings, "batch": batch,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "usage": u.model_dump(), "verdict": verdict})
    return True


# ---------------------------------------------------------------- paper selection
def stratified_sample(df: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    """Pilot sample: thirds by how many knowledge-family terms the abstract uses
    (a free proxy for likely relevance), plus a few literature reviews."""
    terms = [t for fam, ts in criteria()["knowledge_families"].items() if fam != "types" for t in ts]
    text = (df["Title"].fillna("") + " " + df["Abstract"].fillna("")).str.lower()
    hits = text.apply(lambda t: sum(term.lower() in t for term in terms))
    tier = pd.qcut(hits.rank(method="first"), 3, labels=["low", "mid", "high"])
    rng = random.Random(seed)
    reviews = df[df["literature_review"].eq("yes")]
    pick = set(rng.sample(list(reviews["paper_id"]), min(len(reviews), max(1, n // 8))))
    per_tier = (n - len(pick)) // 3 + 1
    for t in ["high", "mid", "low"]:
        ids = [p for p in df.loc[tier == t, "paper_id"] if p not in pick]
        pick |= set(rng.sample(ids, min(len(ids), per_tier)))
    return df[df["paper_id"].isin(pick)].head(n)


def frozen(name: str, make) -> pd.DataFrame:
    """Load a selection file, or create it once with make(). Freezing means later
    runs (and later rankings) never change which papers were selected."""
    f = path("interim") / name
    if not f.exists():
        make().to_csv(f, index=False)
        print(f"froze selection -> {f.name}")
    return pd.read_csv(f)


def pilot_selection(df: pd.DataFrame) -> list[str]:
    n, seed = config()["pilot_size"], config()["pilot_seed"]
    sel = frozen("s03_pilot_selection.csv",
                 lambda: stratified_sample(df, n, seed)[["paper_id", "Title"]])
    return list(sel["paper_id"])


def rescreen_selection(df: pd.DataFrame) -> list[str]:
    """Top N by Haiku score among Haiku includes+unsures, plus a random sample of Haiku
    excludes (recall check). Computed from Haiku's verdicts only, never from a ranking
    that already contains Sonnet results."""
    def make() -> pd.DataFrame:
        haiku = path("interim") / ROLES["screen"][1]
        if not haiku.exists():
            sys.exit("run the Haiku screen first (`make screen-batch`).")
        rows = []
        for line in haiku.open():
            v = json.loads(line)
            decision, _ = decide(v["criteria"])
            rows.append({"paper_id": v["paper_id"], "haiku_decision": decision,
                         "haiku_score": score(v["subscores"])})
        h = pd.DataFrame(rows)
        if len(h) < len(df):
            sys.exit(f"only {len(h)} of {len(df)} papers have a Haiku verdict; finish the batch first.")
        rc = config()["rescreen"]
        top = (h[h["haiku_decision"].isin(rc["top_from"])]
               .sort_values("haiku_score", ascending=False).head(rc["top_n"]).assign(why="top"))
        excl = h[h["haiku_decision"].eq("exclude") & ~h["paper_id"].isin(top["paper_id"])]
        recall = excl.sample(min(len(excl), rc["recall_sample"]), random_state=rc["seed"])
        return pd.concat([top, recall.assign(why="recall check")])

    return list(frozen("s03_rescreen_selection.csv", make)["paper_id"])


# ---------------------------------------------------------------- modes
def run_sync(todo: pd.DataFrame, system, schema, settings, phash, stage) -> None:
    import anthropic
    est = len(todo) * usage.avg_cost_per_paper(stage, settings["id"], batch=False)
    usage.check_budget(est, f"{len(todo)} synchronous calls")
    client = anthropic.Anthropic()
    for i, row in enumerate(todo.to_dict("records"), 1):
        msg = client.messages.create(**request_params(row, system, schema, settings, "5m"))
        ok = handle(msg, row["paper_id"], settings, phash, batch=False, ttl="5m", stage=stage)
        print(f"[{i}/{len(todo)}] {row['paper_id']} {'ok' if ok else 'FAILED'} "
              f"(in {msg.usage.input_tokens}, cache_read {msg.usage.cache_read_input_tokens}, "
              f"out {msg.usage.output_tokens})")


def run_batch(todo: pd.DataFrame, system, schema, settings, phash, stage) -> None:
    """Submit once; every later run checks the saved batch and collects results."""
    import anthropic
    client = anthropic.Anthropic()
    state_file = path("batches") / f"{stage}_{phash}_{settings['id']}.json"

    if state_file.exists():
        state = json.loads(state_file.read_text())
        b = client.messages.batches.retrieve(state["batch_id"])
        print(f"batch {b.id}: {b.processing_status}, counts {b.request_counts.model_dump()}")
        if b.processing_status != "ended":
            print("not finished yet; run this again later.")
            return
        ok = 0
        for entry in client.messages.batches.results(b.id):
            if entry.result.type == "succeeded":
                ok += handle(entry.result.message, entry.custom_id, settings, phash,
                             batch=True, ttl="1h", stage=stage)
            else:
                print(f"  {entry.custom_id}: {entry.result.type}")
        print(f"collected {ok} of {len(state['paper_ids'])}; rerun --batch to resubmit failures.")
        state_file.rename(state_file.with_suffix(".done.json"))
        return

    if todo.empty:
        print("nothing to submit: every paper is already cached.")
        return
    est = len(todo) * usage.avg_cost_per_paper(stage, settings["id"], batch=True)
    usage.check_budget(est, f"a batch of {len(todo)} papers")
    # 1-hour cache TTL: batches can take longer than 5 minutes, so 5m entries would expire.
    requests = [{"custom_id": r["paper_id"],
                 "params": request_params(r, system, schema, settings, "1h")}
                for r in todo.to_dict("records")]
    b = client.messages.batches.create(requests=requests)
    state_file.write_text(json.dumps({"batch_id": b.id, "paper_ids": list(todo["paper_id"]),
                                      "submitted": b.created_at.isoformat()}, indent=1))
    print(f"submitted batch {b.id} with {len(requests)} papers. Run the same command again to "
          f"collect (most batches finish within an hour).")


# ---------------------------------------------------------------- output
def assemble(df: pd.DataFrame, settings, phash, stage, outname) -> None:
    """Write every cached verdict for the current prompt hash to the output jsonl,
    with the quote check applied (so changing the check needs no new API call)."""
    out = path("interim") / outname
    n = flagged = 0
    with out.open("w") as fh:
        for row in df.to_dict("records"):
            rec = cache.get(stage, row["paper_id"], phash, settings["id"])
            if not rec:
                continue
            v = rec["verdict"]
            source = " ".join(str(row.get(k, "")) for k in ("Title", "Abstract", "Author Keywords"))
            flags = enforce(v, source)
            flagged += bool(flags)
            fh.write(json.dumps({"paper_id": row["paper_id"], "model": rec["model"],
                                 "prompt_hash": phash, "flags": flags, **v},
                                ensure_ascii=False) + "\n")
            n += 1
    print(f"{n} of {len(df)} papers have a {stage} verdict under prompt {phash}; "
          f"{flagged} had a quote flag -> {out.name}")


def uncached(df: pd.DataFrame, role: str) -> pd.DataFrame:
    stage = ROLES[role][0]
    _, _, settings, phash = setup(role)
    return df[[not cache.get(stage, p, phash, settings["id"]) for p in df["paper_id"]]]


def estimate(n: int, role: str, batch: bool) -> float:
    return n * usage.avg_cost_per_paper(ROLES[role][0], setup(role)[2]["id"], batch=batch)


def run_role(role: str, todo: pd.DataFrame, batch: bool) -> None:
    system, schema, settings, phash = setup(role)
    stage = ROLES[role][0]
    print(f"{role}: model {settings['id']}, prompt {phash}, {len(todo)} to do")
    if batch:
        run_batch(todo, system, schema, settings, phash, stage)
    elif len(todo):
        run_sync(todo, system, schema, settings, phash, stage)


def assemble_all(df: pd.DataFrame) -> None:
    for role, (stage, outname) in ROLES.items():
        _, _, settings, phash = setup(role)
        assemble(df, settings, phash, stage, outname)


def main() -> None:
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--pilot", action="store_true",
                      help="frozen stratified sample, synchronous, on BOTH models")
    mode.add_argument("--batch", action="store_true",
                      help="Haiku on every remaining paper as a Message Batch (rerun to collect)")
    mode.add_argument("--rescreen", action="store_true",
                      help="Sonnet on the frozen top-N + recall sample, as a batch (rerun to collect)")
    mode.add_argument("--ids", help="comma-separated paper_ids, synchronous, Haiku")
    ap.add_argument("--limit", type=int, help="at most N papers (for testing a mode)")
    ap.add_argument("--dry-run", action="store_true", help="print prompt + estimates, no call")
    a = ap.parse_args()

    df = pd.read_csv(path("interim") / "s02_prefiltered.csv", encoding="utf-8-sig")
    df = df[df["s2_decision"].eq("screen")]

    if a.dry_run:
        system = setup("screen")[0]
        print(system[:1500], "\n...\n", f"[system prompt ~{len(system) // 4} tokens]")
        print(paper_message(df.iloc[0].to_dict()))
        n_p, n_all = config()["pilot_size"], len(uncached(df, "screen"))
        rc = config()["rescreen"]
        n_r = rc["top_n"] + rc["recall_sample"]
        rows = [("pilot, Haiku, sync", estimate(n_p, "screen", False)),
                ("pilot, Sonnet, sync", estimate(n_p, "rescreen", False)),
                (f"Haiku batch, {n_all} papers", estimate(n_all, "screen", True)),
                (f"Sonnet re-screen batch, {n_r} papers", estimate(n_r, "rescreen", True))]
        for what, c in rows:
            print(f"  {what:40s} ${c:.4f}")
        print(f"  {'total (before cache savings)':40s} ${sum(c for _, c in rows):.4f}   "
              f"spent so far ${usage.spent():.4f}, budget ${config()['budget_usd']:.2f}")
        return

    if a.pilot:
        sel = df[df["paper_id"].isin(pilot_selection(df))]
        todo = {r: uncached(sel, r).head(a.limit) for r in ROLES}
        usage.check_budget(sum(estimate(len(t), r, False) for r, t in todo.items()),
                           "the pilot on both models")
        for role, t in todo.items():
            run_role(role, t, batch=False)
    elif a.batch:
        run_role("screen", uncached(df, "screen").head(a.limit), batch=True)
    elif a.rescreen:
        sel = df[df["paper_id"].isin(rescreen_selection(df))]
        run_role("rescreen", uncached(sel, "rescreen").head(a.limit), batch=True)
    elif a.ids:
        sel = df[df["paper_id"].isin(a.ids.split(","))]
        run_role("screen", uncached(sel, "screen").head(a.limit), batch=False)
    else:
        ap.error("choose a mode: --pilot, --batch, --rescreen, --ids or --dry-run")
    assemble_all(df)


if __name__ == "__main__":
    main()
