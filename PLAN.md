# Literature screening pipeline: plan

## Goal

Screen a Scopus export (1,747 records) for a literature review on knowledge
processes in multi-stakeholder urban planning and transition. Produce a
**ranked list of papers to read**, with a reference cut-off at rank 90.

The pipeline only selects and ranks papers. It never summarises papers or
writes any part of the review.

Research questions (used for the relevance score):

- **RQ1:** What are the dominant knowledge processes addressed by
  multi-stakeholder urban planning and transition literature?
- **RQ2:** What (inter)organisational enablers support or hinder the successful
  implementation of these knowledge processes in multi-stakeholder urban
  collaboration ecosystems?

## Principles

1. **Everything is code in this repo.** Each step is a script that reads files
   and writes files. Rerunning the scripts reproduces the result.
2. **Code decides, Claude judges.** Claude gives a verdict per criterion with
   an evidence quote. Code applies the inclusion and exclusion rules, computes
   scores and ranks.
3. **Never pay twice.** Every Claude response is saved, keyed by
   `paper_id + prompt hash + model`. A rerun with unchanged inputs reads the
   cache and makes no API call.
4. **Small first.** Every paid step has a `--limit N` flag and runs on a few
   papers before running on all.
5. **Every cent is logged.** Token usage and cost per call go to
   `runs/usage.csv`. `make cost` prints the total so far.

## Tools: which SDK where

| Stage | Tool | Why |
|---|---|---|
| Abstract screening (~1,400 calls) | Anthropic **client SDK**, Message Batches API, prompt caching, structured output | Same question for every paper. Batches cost about half, and the long criteria prompt is cached. The Agent SDK would add Claude Code's own system prompt and tools to every call, which costs more and adds nothing here. |
| Full text for unsure papers | **Claude Agent SDK** | The route differs per paper: find a copy, search inside it, judge. This is the part to practise agents on. |
| Everything else | Plain Python | Free and deterministic |

## Repository layout

```
lit-screening/
  PLAN.md                  this file
  CLAUDE.md                short instructions for Claude Code
  config.yaml              models, paths, limits, score weights
  criteria.yaml            criteria, definitions, decision rule
  prompts/
    screen_abstract.md     prompt for stage 3 (versioned, hashed)
    fulltext_agent.md      system prompt for stage 6
  data/
    raw/                   Scopus export (git-ignored)
    interim/               outputs of each stage
    fulltext/              downloaded PDFs and extracted text (git-ignored)
    output/                final ranked list and report
    manual/                her manual list, for stage 9 only
  runs/
    cache/                 one JSON file per Claude response
    usage.csv              tokens and cost per call
  src/
    s01_clean.py
    s02_prefilter.py
    s03_screen_abstracts.py
    s04_decide.py
    s05_fetch_fulltext.py
    s06_fulltext_agent.py
    s07_rank.py
    s08_report.py
    s09_evaluate.py
    common/  (config loader, cache, usage logger, schemas)
  tests/
  Makefile                 one target per stage, plus `make cost`
```

## Stages

### S1: Clean (free; already written as `s01_clean.py`)

- Read the semicolon-separated Scopus CSV.
- Remove book chapters, books, notes and retracted papers.
- Remove duplicates by DOI, then by normalised title, keeping the record with
  the longest abstract.
- Label literature reviews: `yes` if Scopus type is Review or the title says
  so; `check` if only the abstract suggests it (S3 confirms).
- Assign stable `paper_id`s (`P0001` …).
- Result on the current export: **1,463 papers** (115 `yes`, 14 `check`).

Output: `data/interim/s01_cleaned.csv`

### S2: Pre-filter (free)

- Papers with no `knowledge` or `learn*` term in title, abstract or author keywords fail the
  knowledge criterion by definition: decision `exclude`, reason `S2: no
  knowledge term`. On the current export this is 35 papers.
- Papers with no abstract: decision `unsure`, reason `no abstract`.

Output: `data/interim/s02_prefiltered.csv`

### S3: Abstract screening (paid, cheap)

One call per paper, through the Batches API. Input: title, abstract, author
keywords, document type. The criteria prompt is the same for every paper and
is cached.

The response follows a JSON schema (see `src/common/schemas.py`):

```json
{
  "paper_id": "P0123",
  "criteria": {
    "IC1_knowledge": {"verdict": "met|not_met|unclear", "quote": "...", "reason": "..."},
    "IC2_urban":     {"verdict": "...", "quote": "...", "reason": "..."},
    "IC3_multistakeholder": {"verdict": "...", "quote": "...", "reason": "..."},
    "EC1_technical": {"verdict": "met|not_met|unclear", "quote": "...", "reason": "..."},
    "EC4_policy_mobilities": {"...": "..."},
    "EC5_only_participation": {"...": "..."},
    "EC6_researcher_citizen": {"...": "..."},
    "EC7_knowledge_city_economy": {"...": "..."}
  },
  "knowledge_families": ["creation", "sharing", "learning"],
  "knowledge_types": ["tacit", "explicit"],
  "is_literature_review": true,
  "is_empirical_case": true,
  "subscores": {
    "knowledge_centrality": 0,
    "rq1_process_fit": 0,
    "rq2_enablers": 0,
    "stakeholder_depth": 0,
    "urban_transition_fit": 0
  },
  "relevance_reason": "one sentence, no summary of findings",
  "confidence": "high|medium|low"
}
```

Subscores are 0–4 with written anchors in `criteria.yaml`. Three of them
grade the inclusion criteria (IC1 = knowledge_centrality, IC2 =
urban_transition_fit, IC3 = stakeholder_depth), so decision and ranking agree.

Rules built into the code, not left to the model:

- Quotes are required for IC `met`/`not_met` and EC `met` only. A required
  quote must appear in the title, abstract or keywords (after normalising
  typography; `...` may join fragments). If it doesn't, the verdict becomes
  `unclear` and the paper is flagged. The check runs when results are
  assembled, so changing it needs no new API call.
- Model settings (model ID, max tokens, thinking, effort) are read from
  `config.yaml` and are part of the cache key. Claude 5 models no longer
  accept `temperature`; thinking is disabled on Haiku 5.5 with low effort, so
  no hidden reasoning tokens are paid for.
- Responses with `stop_reason` other than `end_turn` (e.g.
  `schema_enforcement_failed`) are logged as billed but not cached.

Run order:

Two models, same prompt and schema: **Haiku 5.5 screens everything; Sonnet
5.5 re-screens the part that matters.** Haiku is only there to save cost
(~$0.45 for all papers vs ~$7–9 with Sonnet), so its reliability is measured
twice: in the pilot, and with a recall check on its exclusions. Total budget
is $2 (`budget_usd`).

1. `make dry-run`: the prompt and cost estimates for every step. No API call.
2. `make pilot`: 30 papers (stratified by knowledge-term density, plus a few
   reviews; frozen in `s03_pilot_selection.csv`), synchronous, on **both**
   models, then `make compare`. Read the verdicts yourself and fix the prompt
   if they are wrong. Any prompt change creates a new hash, so old cache
   entries are not reused. **Go/no-go:** if Haiku and Sonnet agree on about 27+
   of 30 decisions, keep Haiku as the first filter; otherwise fix the prompt,
   or screen everything with Sonnet (raise the budget to ~$10).
3. `make screen-batch`: Haiku on all remaining papers as one batch. The script
   saves the batch ID, so a later run collects results instead of
   resubmitting.
4. `make rescreen`: Sonnet as a batch on a selection frozen in
   `s03_rescreen_selection.csv`, computed from Haiku's verdicts only:
   - **top:** the 150 highest Haiku scores among Haiku includes *and* unsures
     (a vague abstract can make Haiku unsure about a relevant paper);
   - **recall check:** 50 random papers Haiku excluded. Sonnet re-screening
     the top can only catch false positives; this sample estimates how many
     relevant papers Haiku drops. If Sonnet includes several, widen the
     re-screen.
5. `make compare`: agreement per group and per criterion, in
   `data/output/model_comparison.xlsx`.

Output: `data/interim/s03_screening.jsonl` (Haiku), `s03_rescreen.jsonl` (Sonnet)

### S4: Decide (free)

Applied in this order:

1. Any exclusion criterion `met` → `exclude` (reason: that criterion).
2. Any inclusion criterion `not_met` → `exclude`.
3. All inclusion criteria `met` → `include`.
4. Otherwise → `unsure`.

Which verdict counts, most trusted first: full text (S6) > Sonnet > Haiku.
So a recall-check paper that Sonnet includes is added back to the list. Both
models' decisions are kept as columns, and disagreements get their own sheet
in the report. For ranking, subscores are averaged where both models judged.

"The abstract doesn't mention it" must lead to `unclear`, not `not_met`.
The prompt says so, and the quote rule above enforces it.

Output: `data/interim/s04_decisions.csv`

### S5: Fetch full text (free; no Claude calls)

For `unsure` papers only:

1. Look up the DOI in OpenAlex and Unpaywall for a legal open-access copy.
2. Download the PDF or HTML into `data/fulltext/` and extract text with
   PyMuPDF into `P0123.txt`.
3. Record the source URL and version (published, accepted or preprint) in
   `data/interim/s05_fulltext_index.csv`.

Only open-access locations reported by these services are used. No shadow
libraries.

### S6: Full-text agent (paid; Agent SDK; run in small batches)

Off in round 1: `fulltext.enabled: false` in `config.yaml` makes S5 and S6
exit straight away, and the list is judged from abstracts only.

One agent session per `unsure` paper that has text from S5.

- **No built-in tools** (`tools=[]`): the agent cannot read files, run
  commands or browse. Its only tools are three custom in-process tools bound
  to one paper (in-process MCP server):
  - `list_sections`: sections found, their length, which are allowed.
  - `read_section(name)`: allowed sections are introduction, methods,
    results, discussion, conclusion (config), plus one extra on request;
    long sections are cut at `max_section_chars`. Sections are split in code
    (`src/common/sections.py`) from heading synonyms, with a by-position
    fallback when headings aren't recognised.
  - `record_verdict`: same schema as S3. Quotes not found in the paper text
    get one chance to be corrected; after that they are downgraded to
    `unclear`.
- **Hook (`PreToolUse`):** logs every tool call to the transcript and denies
  anything that isn't a paper tool.
- **Limits:** `max_turns` and `max_budget_usd` per paper ($0.10) from config;
  the session's `total_cost_usd` is logged; the script stops when the overall
  budget in `config.yaml` is reached.
- **Optional fallback (off by default):** a `find_copy` tool that uses web
  search when S5 found nothing. Web search has its own per-search price, so it
  is capped separately.

Run order: `make fulltext LIMIT=5`, check the transcripts in `runs/`, then
raise the limit.

Papers that stay unsure, or have no free copy, go to a "need full text"
list with the reason.

Output: `data/interim/s06_fulltext_verdicts.jsonl`

### S7: Rank (free)

- Relevance score from the five subscores (each 0–4), weighted as set in
  `config.yaml`, scaled to 0–100. Full-text subscores replace abstract ones
  where they exist.
- Default weights: knowledge centrality 0.30, RQ2 enablers 0.25, RQ1 process
  fit 0.20, stakeholder depth 0.15, urban transition fit 0.10.
- Two tiers: papers judged by Sonnet (tier 1, averaged scores) always rank
  above Haiku-only papers (tier 2), so averaged and single-model scores are
  never compared. S7 warns if tier 1 has fewer includes than the cut-off.
- Ties are broken by confidence, then number of knowledge families, then
  year (newer first). The script prints how many papers tie at the cut-off.
- Mark the reference cut-off at rank 90; ranks 91–130 form a near-miss sheet.
- Unsure papers are scored and ranked separately for the "need full text"
  sheet.

### S8: Report (free)

`data/output/ranked_papers.xlsx` and `.csv`, with these sheets:

- **Ranked:** rank, score, above cut-off (yes/no), title, year, DOI link,
  literature review label, knowledge families, one-line reason, decision
  stage (abstract or full text).
- **Near miss:** ranks 91–130, to check at title level before reading.
- **Need full text:** unsure papers, ranked by abstract score, and why.
- **Excluded:** each with the criterion and quote that excluded it.
- **Run info:** model IDs, prompt hashes, date, total cost.

### S9: Evaluate against her manual list (free; at the very end)

Input: `data/manual/her_list.csv` with DOI or title and her decision.

Report:

- **Recall:** how many of her includes the pipeline included. This matters
  most.
- How many of her includes fall within the top 90.
- Precision and Cohen's kappa.
- Each disagreement with the pipeline's criterion, quote and reason.

## Build order (milestones)

| # | Milestone | Done when |
|---|---|---|
| 1 | Repo, config, S1, S2 | `make prefilter` reproduces 1,463 and 35 (keywords included) |
| 2 | Cache, usage log, schemas, tests | A fake response is cached and logged (`make test`) |
| 3 | S3 pilot on 30 papers, both models | You've read all 30 verdicts; Haiku–Sonnet agreement decides go/no-go |
| 4 | S3 Haiku batch, Sonnet re-screen (top 150 + 50 recall check), S4 | Every paper has a decision; cost is logged; recall check reviewed |
| 5 | S7, S8 | A ranked spreadsheet exists |
| 6 | S5 | Free copies found for some unsure papers |
| 7 | S6 on 5 papers | Transcripts look sensible; cost per paper known |
| 8 | S6 on the rest, rerun S7 and S8 | Final list |
| 9 | S9 | Comparison with her list |

Milestones 1–5 give a usable list before any agent work, so the agent part
can be built and tested slowly without blocking her.

## Cost controls

- Set a monthly spending limit in the Claude Console before the first call.
- Batches API and prompt caching for S3.
- Haiku 5.5 for S3 with thinking off; total budget cap $2.00 in `config.yaml`.
- Cache every response; never repeat a paid call.
- `--limit` on every paid stage; budget cap per run in `config.yaml`.
- S6 reads only sections found by `Grep`, not whole papers.
- After milestone 3, estimate the full cost from the 20-paper pilot before
  running the batch.

## Known risks

- **Abstract-only judgements are less reliable** for IC1 (whether knowledge
  is the focus) and EC2 (knowledge only as a recommendation). These are
  routed to `unsure` rather than guessed.
- **No calibration before running.** Errors will only be known at S9. Reading
  the 20-paper pilot in milestone 3 is the only check before the batch.
- **Not perfectly deterministic.** Even at temperature 0 the model can vary.
  Reproducibility comes from the cache and the logged model IDs and prompt
  hashes.
- **Single-pass exclusions** could hide missed papers. S9 measures this.
- **Scopus data licence:** keep `data/raw/` out of any public repository.
