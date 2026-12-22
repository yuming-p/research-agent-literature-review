# Literature screening pipeline

Screens a Scopus export (1,747 records) for a literature review on knowledge
processes in multi-stakeholder urban planning and transition, and produces a
**ranked reading list** with a cut-off at rank 90.

The pipeline only selects and ranks papers. It never summarises them or
writes review text. Full design and decisions: [PLAN.md](PLAN.md).

## How it works

| Stage | Script | What it does | Cost |
|---|---|---|---|
| S1 | `s01_clean.py` | Drop books/chapters/notes/retracted, de-duplicate, label reviews → 1,463 papers | free |
| S2 | `s02_prefilter.py` | Exclude papers with no `knowledge`/`learn*` term (35) | free |
| S3 | `s03_screen_abstracts.py` | Claude judges each abstract against the criteria, with quotes and 0–4 subscores | paid |
| S4 | `s04_decide.py` | Code applies the decision rule: include / exclude / unsure | free |
| S5 | `s05_fetch_fulltext.py` | Legal open-access PDFs (OpenAlex) for top unsure papers | free |
| S6 | `s06_fulltext_agent.py` | **Agent SDK**: reads selected sections of a paper and gives a verdict | paid |
| S7 | `s07_rank.py` | Weighted relevance score, ranking, cut-off | free |
| S8 | `s08_report.py` | `data/output/ranked_papers.xlsx` | free |
| — | `compare_models.py` | Haiku vs Sonnet agreement | free |

**Principles:** Claude judges, code decides. Every quote is checked against
the source text. Every response is cached (a rerun costs nothing). Every call
is logged to `runs/usage.csv`, and a budget cap in `config.yaml` stops any
paid step before it runs.

**Two models:** Haiku 5.5 screens every paper (cheap). Sonnet 5.5 re-screens
the top 150 by Haiku score (from Haiku's includes *and* unsures) plus 50
random Haiku exclusions as a recall check. Wherever Sonnet judged a paper,
its verdict decides. The final ranking puts papers judged by both models
(averaged score) above Haiku-only papers, so the two kinds of score are never
mixed.

**Client SDK vs Agent SDK:** S3 asks the same question of every paper, so it
uses plain Messages calls (Batches API, prompt caching, structured outputs).
S6 is the only agent: per paper it chooses which sections to read, through
three custom tools that only see that one paper (no built-in tools). Read
`src/s06_fulltext_agent.py` top to bottom to learn the Agent SDK.

## Run

```bash
# once: put ANTHROPIC_API_KEY=... in .env (git-ignored)
make prefilter          # S1 + S2
make dry-run            # prompt + cost estimates, no API call
make pilot              # 30 papers on both models, then comparison
make screen-batch       # Haiku on all; run again later to collect
make rescreen           # Sonnet on top 150 + 50; run again later to collect
make compare            # Haiku vs Sonnet
make report             # decisions, ranking, Excel report
# optional, set fulltext.enabled: true in config.yaml first
make fulltext-fetch LIMIT=20
make fulltext LIMIT=5   # transcripts in runs/transcripts/
make cost               # spend so far
make test
```

## Checking the model by hand

`make review` writes `data/output/review_sheet.xlsx` (it never overwrites a
filled-in sheet). It holds 160 papers in random order: the top 90, ranks
91–130, and 30 random papers the model excluded.

1. **Review** sheet: read the title and abstract, and fill in
   `human_decision` (include / exclude / unsure) *before* looking at the model.
2. **Model reasoning** sheet: then look up the same `review_id` to see each
   criterion's verdict, quote and reason. Name any criterion the model got
   wrong in `wrong_criterion`.
3. `make evaluate-review` (works on a partly filled sheet) reports:
   - precision of the top 90;
   - how many near misses deserved a place;
   - the miss rate among exclusions;
   - which criteria the model gets wrong.

   Disagreements go to `data/output/review_disagreements.csv`.

Agent sessions can be checked in `runs/transcripts/`, and Haiku vs Sonnet in
`data/output/model_comparison.xlsx`.

Settings live in `config.yaml`, criteria in `criteria.yaml`, prompts in `prompts/`.

## Results of the first run (Dec 2026)

- Total cost **$1.63** of a $2.00 budget (Haiku all papers $0.31, Sonnet
  re-screen $0.98, agent 5 papers $0.34).
- **Pilot:** Haiku and Sonnet agreed on 19 of 30 decisions, but rank scores
  correlated at 0.92. Haiku is over-cautious (often "unsure" on IC3), not wrong.
- **Recall check:** of 48 Haiku exclusions, Sonnet included none.
- **Re-screen:** 7 papers Haiku marked unsure were included by Sonnet, 5 of
  them now in the top 90. 7 Haiku includes were excluded by Sonnet, 4 under
  EC4 (policy mobilities).
- **Final list:** 395 includes, 116 of them in tier 1 (re-screened by Sonnet),
  so the top 90 is entirely tier 1.
- **Agent (5 papers, ~$0.07 each):** all 5 resolved (4 include, 1 exclude),
  reading 1–2 sections each; 3 entered the top 90.

## Open points

- **EC4 and city-to-city learning:** decide whether cross-city learning
  counts as "policy mobilities" (P0656, P0556, P0543, P0455).
- **Quotes are checked for presence, not for proof:** P0556's full-text
  include rests on a weak quote. Check it by hand.
- Compare the list with the manual screening (`make evaluate`, S9).
- `data/interim/` and `data/output/` contain Scopus abstracts. Don't commit them.
