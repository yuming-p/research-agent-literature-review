"""Never pay twice: one JSON file per Claude response.

Key = stage + paper_id + prompt hash + model. The prompt hash covers everything
that can change the answer (prompt text, criteria, schema, model settings), so
editing the prompt or criteria makes old entries unused rather than wrong.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .config import path


def sha(*parts: object, n: int = 12) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(json.dumps(p, sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()[:n]


def _file(stage: str, paper_id: str, prompt_hash: str, model: str) -> Path:
    d = path("cache") / stage
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{paper_id}__{prompt_hash}__{model}.json"


def get(stage: str, paper_id: str, prompt_hash: str, model: str) -> dict | None:
    f = _file(stage, paper_id, prompt_hash, model)
    return json.loads(f.read_text()) if f.exists() else None


def put(stage: str, paper_id: str, prompt_hash: str, model: str, record: dict) -> None:
    f = _file(stage, paper_id, prompt_hash, model)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=1, ensure_ascii=False))
    tmp.replace(f)  # atomic: a crash never leaves half a file
