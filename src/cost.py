"""Print total spend so far, by stage and model (free). Usage: python src/cost.py"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common import usage  # noqa: E402
from common.config import config  # noqa: E402

rows = usage.rows()
if not rows:
    print("no paid calls logged yet.")
else:
    df = pd.DataFrame(rows)
    for c in ["input_tokens", "cache_write_tokens", "cache_read_tokens", "output_tokens", "cost_usd"]:
        df[c] = pd.to_numeric(df[c])
    g = df.groupby(["stage", "model", "batch"]).agg(
        calls=("cost_usd", "size"), input=("input_tokens", "sum"),
        cache_read=("cache_read_tokens", "sum"), output=("output_tokens", "sum"),
        usd=("cost_usd", "sum"), usd_per_call=("cost_usd", "mean"))
    print(g.round(5).to_string())
print(f"\ntotal ${usage.spent():.4f} of budget ${config()['budget_usd']:.2f}")
