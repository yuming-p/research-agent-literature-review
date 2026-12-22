"""Split a paper's extracted text into named sections (free, deterministic).

PDF headings vary ("Background", "Research design", "Concluding remarks", "4.
Results and discussion"), so each canonical section has synonyms. A combined
heading such as "Results and discussion" is filed under both names.
If too few sections are found, a fallback gives first/middle/last parts.
"""
from __future__ import annotations

import re

SYNONYMS = {
    "abstract": ["abstract", "summary"],
    "introduction": ["introduction", "background", "problem statement", "context and aims"],
    "literature": ["literature review", "theoretical framework", "theoretical background",
                   "conceptual framework", "theory", "state of the art", "related work"],
    "methods": ["methods", "methodology", "method", "research design", "materials and methods",
                "data and methods", "research approach", "approach", "study area",
                "case study", "case description", "the case", "data collection"],
    "results": ["results", "findings", "analysis", "empirical findings", "case findings"],
    "discussion": ["discussion", "reflection", "reflections", "implications"],
    "conclusion": ["conclusion", "conclusions", "concluding remarks", "final remarks",
                   "conclusions and recommendations", "summary and conclusions"],
    "references": ["references", "bibliography", "literature cited", "acknowledgements",
                   "acknowledgments"],
}

# A heading line: optional numbering ("3.", "3.1", "IV."), a short title, nothing else.
_HEAD = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?|[IVX]+\.)?\s*([A-Za-z][A-Za-z ,&:\-]{2,60})\s*$")


def _canonical(title: str) -> list[str]:
    t = title.lower().strip(" :.")
    found = [name for name, syns in SYNONYMS.items()
             if any(t == s or t.startswith(s + " ") or t.endswith(" " + s) for s in syns)]
    if "results" in t and "discussion" in t:
        found = ["results", "discussion"]
    return found


def split(text: str) -> dict[str, str]:
    lines = text.splitlines()
    marks = []  # (line index, [canonical names])
    for i, line in enumerate(lines):
        m = _HEAD.match(line)
        if m and (names := _canonical(m.group(1))):
            marks.append((i, names))
    sections: dict[str, str] = {}
    for j, (i, names) in enumerate(marks):
        end = marks[j + 1][0] if j + 1 < len(marks) else len(lines)
        body = "\n".join(lines[i + 1:end]).strip()
        for n in names:
            if len(body) > len(sections.get(n, "")):  # keep the longest match (skip ToC lines)
                sections[n] = body
    sections.pop("references", None)
    useful = {"introduction", "methods", "results", "discussion", "conclusion"}
    if len(useful & sections.keys()) < 2:  # headings not recognised: fallback by position
        n = len(text)
        sections = {"introduction": text[: n // 6], "methods": text[n // 6: n // 3],
                    "results": text[n // 3: 2 * n // 3], "discussion": text[2 * n // 3: 5 * n // 6],
                    "conclusion": text[5 * n // 6:], "_fallback": "yes"}
    return sections
