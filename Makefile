PY := uv run python
LIMIT ?=
IDS ?=
lim = $(if $(LIMIT),--limit $(LIMIT),)
ids = $(if $(IDS),--ids $(IDS),)

.PHONY: clean prefilter dry-run pilot screen screen-batch rescreen compare decide rank report \
        fulltext-fetch fulltext evaluate review evaluate-review cost test

clean:                       ## S1
	$(PY) src/s01_clean.py
prefilter: clean             ## S1 + S2
	$(PY) src/s02_prefilter.py

dry-run:                     ## S3 prompt preview + cost estimates for every step, no API call
	$(PY) src/s03_screen_abstracts.py --dry-run
pilot:                       ## S3 pilot: 30 frozen papers on Haiku AND Sonnet, then compare
	$(PY) src/s03_screen_abstracts.py --pilot $(lim)
	$(PY) src/compare_models.py
screen:                      ## S3 on specific papers (IDS=P0001,P0002), Haiku, synchronous
	$(PY) src/s03_screen_abstracts.py $(ids) $(lim)
screen-batch:                ## S3 Haiku on everything: submit, then run again to collect
	$(PY) src/s03_screen_abstracts.py --batch $(lim)
rescreen:                    ## S3 Sonnet on top 150 + 50 recall-check: submit, run again to collect
	$(PY) src/s03_screen_abstracts.py --rescreen $(lim)
compare:                     ## Haiku vs Sonnet on every paper both judged
	$(PY) src/compare_models.py

decide:                      ## S4
	$(PY) src/s04_decide.py
rank: decide                 ## S4 + S7
	$(PY) src/s07_rank.py
report: rank                 ## S4 + S7 + S8
	$(PY) src/s08_report.py

fulltext-fetch:              ## S5 (only if fulltext.enabled)
	$(PY) src/s05_fetch_fulltext.py $(lim)
fulltext:                    ## S6 agent (only if fulltext.enabled), LIMIT default 5
	$(PY) src/s06_fulltext_agent.py $(lim) $(ids)

evaluate:                    ## S9 (against a manual screening list)
	$(PY) src/s09_evaluate.py
review:                      ## workbook for a human to check the model (never overwrites)
	$(PY) src/review_sheet.py
evaluate-review:             ## score the model against the filled-in review sheet
	$(PY) src/evaluate_review.py
cost:
	$(PY) src/cost.py
test:
	$(PY) -m pytest -q tests
