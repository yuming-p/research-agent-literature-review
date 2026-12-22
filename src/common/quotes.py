"""Code decides, Claude judges: every quote must really be in the source text.

A verdict whose quote can't be found becomes "unclear" and the paper is flagged.
Text is normalised first so typography (curly quotes, dashes, line breaks,
hyphenation) doesn't make a correct quote fail.
"""
from __future__ import annotations

import re
import unicodedata

from .config import criterion_names

_TRANS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                        "‐": "-", "‑": "-", "−": "-", "\u00a0": " "})


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", str(text)).translate(_TRANS).lower()
    t = re.sub(r"(?<=\w)-[ \t]*\n\s*(?=\w)", "", t)  # re-join words hyphenated across lines
    t = re.sub(r"[\"'`]", "", t)             # drop quote marks entirely
    return re.sub(r"\s+", " ", t).strip()


def found(quote: str, source_norm: str) -> bool:
    """True if every fragment of the quote (split on ...) appears in the normalised source."""
    q = norm(quote).strip(" .")
    if not q:
        return False
    frags = [f.strip(" .,;:") for f in re.split(r"\.\.\.|…|\[\.\.\.\]", q)]
    return all(f and f in source_norm for f in frags)


def needs_quote(criterion: str, verdict: str) -> bool:
    """Inclusion criteria: met and not_met need evidence. Exclusion: only met."""
    inc, _ = criterion_names()
    if criterion in inc:
        return verdict in ("met", "not_met")
    return verdict == "met"


def enforce(verdict: dict, source_text: str) -> list[str]:
    """Downgrade unsupported verdicts to unclear, in place. Returns the flags raised."""
    src = norm(source_text)
    flags = []
    for name, c in verdict["criteria"].items():
        if needs_quote(name, c["verdict"]) and not found(c["quote"], src):
            flags.append(f"{name}: quote not found, {c['verdict']} -> unclear")
            c["original_verdict"], c["verdict"] = c["verdict"], "unclear"
    return flags
