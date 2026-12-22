"""Every cent is logged: one row per paid call in runs/usage.csv, plus the budget gate."""
from __future__ import annotations

import csv
import sys
from datetime import datetime, timezone

from .config import config, path

FIELDS = ["time", "stage", "paper_id", "model", "batch", "input_tokens",
          "cache_write_tokens", "cache_read_tokens", "output_tokens", "cost_usd"]


def token_cost(model: str, inp: int, out: int, cache_write: int = 0, cache_read: int = 0,
               batch: bool = False, cache_ttl: str = "5m") -> float:
    """Price one call. `inp` excludes cached tokens, as in the API's usage block."""
    p = config()["prices"][model]
    write_mult = 2.0 if cache_ttl == "1h" else 1.25
    usd = (inp * p["input"] + out * p["output"] + cache_write * p["input"] * write_mult
           + cache_read * p["cache_read"]) / 1e6
    return usd * (0.5 if batch else 1.0)


def log(stage: str, paper_id: str, model: str, *, batch: bool = False, input_tokens: int = 0,
        output_tokens: int = 0, cache_write_tokens: int = 0, cache_read_tokens: int = 0,
        cost_usd: float | None = None, cache_ttl: str = "5m") -> float:
    """Append one row. Give cost_usd directly (Agent SDK reports it) or let it be computed."""
    if cost_usd is None:
        cost_usd = token_cost(model, input_tokens, output_tokens, cache_write_tokens,
                              cache_read_tokens, batch, cache_ttl)
    f = path("usage")
    new = not f.exists()
    with f.open("a", newline="") as fh:
        w = csv.DictWriter(fh, FIELDS)
        if new:
            w.writeheader()
        w.writerow({"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "stage": stage, "paper_id": paper_id, "model": model, "batch": batch,
                    "input_tokens": input_tokens, "cache_write_tokens": cache_write_tokens,
                    "cache_read_tokens": cache_read_tokens, "output_tokens": output_tokens,
                    "cost_usd": round(cost_usd, 6)})
    return cost_usd


def rows() -> list[dict]:
    f = path("usage")
    return list(csv.DictReader(f.open())) if f.exists() else []


def spent() -> float:
    return sum(float(r["cost_usd"]) for r in rows())


def avg_cost_per_paper(stage: str, model: str, batch: bool) -> float:
    """Average from real logged calls if any, else from the token estimate in config."""
    def scaled(x: dict) -> float:  # convert a logged sync cost to batch price or back
        was_batch = x["batch"] == "True"
        factor = 1.0 if was_batch == batch else (0.5 if batch else 2.0)
        return float(x["cost_usd"]) * factor

    r = [scaled(x) for x in rows() if x["stage"] == stage and x["model"] == model]
    if r:
        return sum(r) / len(r)
    est = config()["estimate_tokens_per_paper"]
    return token_cost(model, est["input"], est["output"], batch=batch)


def check_budget(estimate_usd: float, what: str) -> None:
    """Stop the script if this run could take total spend past budget_usd."""
    budget, so_far = config()["budget_usd"], spent()
    print(f"[budget] spent ${so_far:.4f} of ${budget:.2f}; {what} is estimated at ${estimate_usd:.4f}")
    if so_far + estimate_usd > budget:
        sys.exit(f"[budget] refusing to run: ${so_far + estimate_usd:.4f} would exceed "
                 f"budget_usd ${budget:.2f} in config.yaml. Lower --limit or raise the budget.")


def remaining() -> float:
    return config()["budget_usd"] - spent()
