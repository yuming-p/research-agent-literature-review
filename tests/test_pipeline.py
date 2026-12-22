from types import SimpleNamespace

from conftest import make_verdict

from common import cache, usage
from common.quotes import enforce, found, norm
from common.schemas import validate, verdict_schema
from common.sections import split
from s04_decide import decide


# ---------------------------------------------------------------- quotes
def test_quote_normalisation():
    src = norm("The city’s “knowledge co-production” —\nwith firms and NGOs.")
    assert found('the city\'s "knowledge co-production" - with firms', src)
    assert found("knowledge co-production ... firms and NGOs", src)
    assert not found("knowledge transfer", src)
    assert not found("", src)


def test_enforce_downgrades_missing_quote_only_where_needed():
    v = make_verdict()
    v["criteria"]["IC1_knowledge"]["quote"] = "words not in the abstract"
    v["criteria"]["EC1_technical"].update(verdict="met", quote="sensor networks")
    flags = enforce(v, "We study knowledge sharing between city and firms using sensor networks.")
    assert v["criteria"]["IC1_knowledge"]["verdict"] == "unclear"
    assert v["criteria"]["EC1_technical"]["verdict"] == "met"       # quote found
    assert v["criteria"]["EC4_policy_mobilities"]["verdict"] == "not_met"  # needs no quote
    assert len(flags) == 1


# ---------------------------------------------------------------- decision rule
def test_decide_rules():
    assert decide(make_verdict()["criteria"]) == ("include", "")
    assert decide(make_verdict(EC7_knowledge_city_economy="met")["criteria"])[0] == "exclude"
    assert decide(make_verdict(IC3_multistakeholder="not_met")["criteria"]) == (
        "exclude", "IC3_multistakeholder")
    d, why = decide(make_verdict(IC1_knowledge="unclear")["criteria"])
    assert d == "unsure" and "IC1" in why
    # exclusion beats inclusion
    assert decide(make_verdict(IC1_knowledge="unclear", EC1_technical="met")["criteria"]) == (
        "exclude", "EC1_technical")


# ---------------------------------------------------------------- schema
def test_schema_is_strict_everywhere():
    def walk(s):
        if s.get("type") == "object":
            assert s["additionalProperties"] is False
            assert set(s["required"]) == set(s["properties"])
            for p in s["properties"].values():
                walk(p)
        if s.get("type") == "array":
            walk(s["items"])
        assert "minimum" not in s and "maximum" not in s
    walk(verdict_schema())
    assert validate(make_verdict()) == []


# ---------------------------------------------------------------- cache + usage (milestone 2)
def test_fake_response_is_cached_and_logged(tmp_root):
    import s03_screen_abstracts as s03
    import json
    system, schema, settings, phash = s03.setup()
    msg = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text=json.dumps(make_verdict()))],
        usage=SimpleNamespace(input_tokens=300, output_tokens=500, cache_creation_input_tokens=0,
                              cache_read_input_tokens=2000,
                              model_dump=lambda: {"input_tokens": 300}))
    assert s03.handle(msg, "P9999", settings, phash, batch=True, ttl="1h")
    assert cache.get("s03", "P9999", phash, settings["id"])["verdict"]["confidence"] == "high"
    expected = usage.token_cost(settings["id"], 300, 500, 0, 2000, batch=True)
    assert abs(usage.spent() - expected) < 1e-6 and expected < 0.001


def test_unusable_response_is_logged_not_cached(tmp_root):
    import s03_screen_abstracts as s03
    system, schema, settings, phash = s03.setup()
    msg = SimpleNamespace(stop_reason="schema_enforcement_failed", content=[],
                          usage=SimpleNamespace(input_tokens=10, output_tokens=10,
                                                cache_creation_input_tokens=0,
                                                cache_read_input_tokens=0))
    assert not s03.handle(msg, "P9998", settings, phash, batch=False, ttl="5m")
    assert cache.get("s03", "P9998", phash, settings["id"]) is None
    assert usage.spent() > 0  # billed, so logged


def test_budget_gate(tmp_root):
    import pytest
    from common.config import config
    usage.log("s03", "P1", "claude-haiku-5-5", cost_usd=config()["budget_usd"] - 0.05)
    with pytest.raises(SystemExit):
        usage.check_budget(0.10, "test")
    usage.check_budget(0.04, "test")  # fits


# ---------------------------------------------------------------- sections
def test_sections_split_and_combined_heading():
    text = "\n".join(["1. Introduction", "intro " * 50, "2. Methods", "meth " * 50,
                      "3. Results and discussion", "res " * 50, "4. Conclusions", "conc " * 50,
                      "References", "ref " * 50])
    s = split(text)
    assert {"introduction", "methods", "results", "discussion", "conclusion"} <= s.keys()
    assert "references" not in s and "_fallback" not in s
    assert s["results"] == s["discussion"]


def test_sections_fallback():
    assert split("no headings here " * 500)["_fallback"] == "yes"


# ---------------------------------------------------------------- S6 agent tools (no API call)
def test_agent_tools_enforce_limits_and_quotes():
    import asyncio
    import s06_fulltext_agent as s6
    text = "\n".join(["1. Introduction", "We study knowledge sharing between city and firms. " * 20,
                      "2. Literature review", "lit " * 100, "3. Case description", "case " * 100,
                      "4. Methods", "meth " * 50, "5. Conclusions", "conc " * 50])
    state = {}
    t = {x.name: x.handler for x in s6.build_tools(text, state)}
    run = asyncio.run
    assert "introduction" in run(t["list_sections"]({}))["content"][0]["text"]
    assert not run(t["read_section"]({"name": "methods"})).get("is_error")       # allowed
    assert not run(t["read_section"]({"name": "literature"})).get("is_error")    # the 1 extra
    assert run(t["read_section"]({"name": "references"}))["is_error"]           # doesn't exist
    assert state["read"] == ["methods", "literature"]
    bad = make_verdict()
    bad["criteria"]["IC2_urban"]["quote"] = "invented quote"
    assert run(t["record_verdict"](bad))["is_error"]            # first try: asked to fix
    assert state["verdict"] is None
    assert not run(t["record_verdict"](bad)).get("is_error")    # second try: accepted...
    assert state["verdict"] is not None                         # ...and downgraded later by enforce()


# ---------------------------------------------------------------- two-model flow (no API call)
def test_two_model_flow_end_to_end(tmp_root):
    """Fake Haiku verdicts for all, fake Sonnet for pilot + re-screen selection, then
    S4/S7/S8/compare run and Sonnet decides wherever it judged."""
    import json
    import random
    import shutil
    from common.config import ROOT, path
    import pandas as pd
    import s03_screen_abstracts as s03
    import s04_decide, s07_rank, s08_report, compare_models

    for f in ("s01_cleaned.csv", "s02_prefiltered.csv"):
        shutil.copy(ROOT / "data/interim" / f, path("interim") / f)
    df = pd.read_csv(path("interim") / "s02_prefiltered.csv", encoding="utf-8-sig")
    df = df[df["s2_decision"].eq("screen")]
    rng = random.Random(3)

    def fake(pid):
        v = make_verdict(IC1_knowledge=rng.choice(["met", "met", "unclear", "not_met"]))
        v["subscores"] = {k: rng.randint(0, 4) for k in v["subscores"]}
        return {"paper_id": pid, "model": "fake", "prompt_hash": "x", "flags": [], **v}

    with open(path("interim") / "s03_screening.jsonl", "w") as fh:
        for pid in df["paper_id"]:
            fh.write(json.dumps(fake(pid)) + "\n")
    pilot = s03.pilot_selection(df)
    sel = s03.rescreen_selection(df)
    rc = __import__("common.config", fromlist=["config"]).config()["rescreen"]
    assert len(pilot) == 30 and len(sel) == rc["top_n"] + rc["recall_sample"]
    assert s03.rescreen_selection(df) == sel  # frozen: same on second call
    sonnet = {pid: fake(pid) for pid in set(pilot) | set(sel)}
    with open(path("interim") / "s03_rescreen.jsonl", "w") as fh:
        for v in sonnet.values():
            fh.write(json.dumps(v) + "\n")

    s04_decide.main(); s07_rank.main(); s08_report.main(); compare_models.main()
    d = pd.read_csv(path("interim") / "s04_decisions.csv").set_index("paper_id")
    for pid, v in sonnet.items():  # Sonnet decides wherever it judged
        assert d.loc[pid, "decision"] == s04_decide.decide(v["criteria"])[0]
        assert d.loc[pid, "decision_stage"] == "abstract, Sonnet"
    assert (path("output") / "model_comparison.xlsx").exists()
    r = pd.read_csv(path("interim") / "s07_ranked.csv")
    inc = r[r["decision"].eq("include")].sort_values("rank")
    assert inc["tier"].is_monotonic_increasing  # every tier-1 paper ranks above every tier-2
    assert set(inc.loc[inc["tier"].eq(1), "paper_id"]) <= set(sonnet)
    # review sheet: right group sizes, shuffled, reasoning comes from the deciding model
    import review_sheet
    key = review_sheet.build_key()
    sizes = key["group"].value_counts().to_dict()
    assert sizes["top 90"] == 90 and sizes["excluded sample"] == 30
    assert set(key.loc[key.group.eq("excluded sample"), "model_decision"]) == {"exclude"}
    assert key["group"].iloc[:20].nunique() > 1  # shuffled, not grouped
    titles = pd.read_csv(path("interim") / "s01_cleaned.csv").set_index("paper_id")["Title"]
    reasons = review_sheet.reasoning_rows(key, titles).set_index("paper_id")
    for pid in set(key["paper_id"]) & set(sonnet):
        assert reasons.loc[pid, "decided_by"] == "abstract, Sonnet"
