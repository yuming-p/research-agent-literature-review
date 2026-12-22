"""Build prompts from prompts/*.md templates + criteria.yaml, and hash them."""
from __future__ import annotations

import yaml

from .cache import sha
from .config import ROOT, criteria


def criteria_block() -> str:
    """The criteria as YAML text, inserted into the prompt templates."""
    c = criteria()
    keep = ["working_title", "research_questions", "knowledge_families", "inclusion",
            "exclusion", "verdict_rules", "subscores", "confidence"]
    return yaml.safe_dump({k: c[k] for k in keep}, sort_keys=False, allow_unicode=True, width=100)


def render(template_name: str) -> str:
    return (ROOT / "prompts" / template_name).read_text().replace("{{criteria}}", criteria_block())


def prompt_hash(system_prompt: str, schema: dict, model_settings: dict) -> str:
    return sha(system_prompt, schema, model_settings)


def paper_message(row: dict) -> str:
    """The per-paper user message: only what the criteria are judged on."""
    def g(k):
        v = row.get(k, "")
        return "" if v is None or str(v) == "nan" else str(v)
    return (f"paper_id: {row['paper_id']}\n"
            f"Document type: {g('Document Type')}\n"
            f"Title: {g('Title')}\n"
            f"Author keywords: {g('Author Keywords')}\n"
            f"Abstract: {g('Abstract')}")
