# Project notes for Claude Code

- Read PLAN.md before starting any task. Build milestones in order.
- Python 3.11+, dependencies managed by uv, run stages via the Makefile.
- Every stage is a script in src/ that reads from and writes to data/; no manual steps.
- Never make a paid Claude API call without the cache and the usage logger.
  Every paid script needs a `--limit` flag and must respect the budget in config.yaml.
- Criteria live in criteria.yaml and prompts in prompts/. Don't hard-code either.
- Never commit data/raw/, data/fulltext/ or .env.
- The pipeline selects and ranks papers only. It never summarises them or writes review text.
