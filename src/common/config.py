"""Load config.yaml, criteria.yaml and .env. Every stage imports from here."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]   # config, criteria, prompts
DATA_ROOT = ROOT                              # data/ and runs/ (tests point this elsewhere)


def _load_dotenv() -> None:
    """Minimal .env reader (KEY=VALUE lines) so ANTHROPIC_API_KEY never lives in code."""
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


@lru_cache
def config() -> dict:
    return yaml.safe_load((ROOT / "config.yaml").read_text())


@lru_cache
def criteria() -> dict:
    return yaml.safe_load((ROOT / "criteria.yaml").read_text())


def path(key: str) -> Path:
    """Absolute path for a key in config.yaml `paths`, e.g. path('interim')."""
    p = DATA_ROOT / config()["paths"][key]
    if not p.suffix:  # a directory
        p.mkdir(parents=True, exist_ok=True)
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
    return p


def criterion_names() -> tuple[list[str], list[str]]:
    c = criteria()
    return list(c["inclusion"]), list(c["exclusion"])


def subscore_names() -> list[str]:
    return list(criteria()["subscores"])


def family_names() -> list[str]:
    return [k for k in criteria()["knowledge_families"] if k != "types"]
